"""Regression tests for Gemini activation hardening, look-ahead/slippage guards,
push test/preferences endpoints, and Phase 2 Discord webhook integration.
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest
import redis.asyncio as aioredis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, diagnose_gemini_key_shape, get_settings
from app.core.database import get_db_session
from app.main import create_app
from app.models.market import MarketSnapshot
from app.models.news import NewsArticle
from app.models.notification import DevicePushToken
from app.models.signal import CatalystAnalysis, TradingSignal
from app.schemas.signal import CatalystExtraction
from app.services.ai.base import AIAnalysisInput, AIQuotaDeferredError
from app.services.ai.catalyst_analyzer import CatalystAnalyzer
from app.services.ai.gemini_provider import GeminiAIProvider
from app.services.notifications.discord_dispatcher import (
    DiscordDispatcher,
    QUEUE_DISCORD_RETRY,
    mask_discord_webhook,
    validate_discord_webhook_url,
)


def _sample_catalyst_json() -> str:
    return CatalystExtraction(
        catalyst_type="EARNINGS_BEAT_RAISE",
        direction="BULLISH",
        materiality_score=90.0,
        priced_in_assessment="FRESH_CATALYST",
        reasoning_summary="Verified quarterly revenue beat.",
    ).model_dump_json()


def test_aq_key_shape_diagnostic_never_exposes_secret() -> None:
    fake_aq = "AQ." + ("A" * 50)
    assert len(fake_aq) == 53
    diag = diagnose_gemini_key_shape(fake_aq)
    assert diag["configured"] is True
    assert diag["matches_aiza_format"] is True
    assert diag["length"] == 53
    assert fake_aq not in diag["hint"]

    too_short_aq = "AQ.short"
    diag_bad = diagnose_gemini_key_shape(too_short_aq)
    assert diag_bad["matches_aiza_format"] is False
    assert too_short_aq not in diag_bad["hint"]


@pytest.mark.asyncio
async def test_gemini_503_exhaustion_falls_back_across_models_and_defers_all_503(
    redis_client: aioredis.Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _fast_sleep(_delay: float) -> None:
        return None

    monkeypatch.setattr("app.services.ai.gemini_provider.asyncio.sleep", _fast_sleep)

    item = AIAnalysisInput(
        item_id="MSFT:1",
        symbol="MSFT",
        headline="Microsoft Reports Record Cloud Revenue",
        teaser="Official earnings release.",
        body="Full text.",
        source_name="Business Wire",
        novelty_score=0.96,
        is_recap=False,
        snapshot=None,
    )

    # 1. Model 1 returns 503 x3 -> seamlessly falls back to free-tier model 2 (gemini-3.6-flash)
    calls: list[str] = []

    async def fn_model1_503(model: str, _prompt: str, _schema: dict[str, Any]) -> tuple[str, int]:
        calls.append(model)
        if model == "gemini-3.5-flash-lite":
            raise RuntimeError("503 UNAVAILABLE: high demand")
        return _sample_catalyst_json(), 410

    provider = GeminiAIProvider(Settings(gemini_api_key="test-key"), generate_fn=fn_model1_503)
    out = await provider.analyze_single(item)
    assert calls == [
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash-lite",
        "gemini-3.6-flash",
    ]
    assert out.model_name == "gemini-3.6-flash"
    assert provider.model_name == "gemini-3.6-flash"

    # 2. All free-tier models return 503 -> CatalystAnalyzer defers safely (not DLQ!)
    async def fn_all_503(_model: str, _prompt: str, _schema: dict[str, Any]) -> tuple[str, int]:
        raise RuntimeError("503 UNAVAILABLE: high demand")

    settings = Settings(gemini_api_key="test-key")
    analyzer = CatalystAnalyzer(
        settings, provider=GeminiAIProvider(settings, generate_fn=fn_all_503)
    )
    with pytest.raises(AIQuotaDeferredError) as exc_info:
        await analyzer.analyze_batch([item], redis=redis_client)
    assert exc_info.value.reason == "upstream_unavailable"
    assert exc_info.value.retry_at_epoch >= time.time() + 30.0


@pytest.mark.asyncio
async def test_performance_look_ahead_guard_and_round_trip_slippage(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "development")
    get_settings.cache_clear()
    now = datetime.now(timezone.utc) - timedelta(hours=1)

    art1 = NewsArticle(
        id=uuid.uuid4(),
        provider="company_ir",
        external_id="perf-audit-1",
        headline="NVDA Audit Signal",
        source_name="Business Wire",
        source_credibility_tier=1,
        source_credibility_score=0.95,
        published_at=now,
        ingested_at=now,
        novelty_score=0.95,
        is_recap=False,
        is_synthetic=False,
    )
    cat1 = CatalystAnalysis(
        id=uuid.uuid4(),
        article_id=art1.id,
        symbol="NVDA",
        model_name="gemini-3.5-flash-lite",
        catalyst_type="EARNINGS_BEAT_RAISE",
        direction="BULLISH",
        materiality_score=90.0,
        priced_in_assessment="FRESH_CATALYST",
        reasoning_summary="Beat and raise.",
        llm_confidence=0.0,
        is_synthetic=False,
    )
    # Valid entry snapshot with 0.10% spread (10 bps) -> cost = max(10, (0.10+0.05)*100) = 15 bps
    entry_ok = MarketSnapshot(
        id=uuid.uuid4(),
        symbol="NVDA",
        provider="massive",
        captured_at=now,
        as_of_timestamp=now,
        market_session="regular",
        last_price=100.0,
        bid_ask_spread_pct=0.10,
        data_freshness="real_time",
        delay_minutes=0,
        is_synthetic=False,
    )
    sig_ok = TradingSignal(
        id=uuid.uuid4(),
        article_id=art1.id,
        catalyst_id=cat1.id,
        market_snapshot_id=entry_ok.id,
        symbol="NVDA",
        signal_type="BUY",
        composite_score=90.0,
        confidence_tier="HIGH",
        risk_level="LOW",
        time_horizon="SWING_1_5D",
        credibility_score=0.95,
        novelty_score=0.95,
        reaction_score=0.90,
        volume_score=0.90,
        liquidity_score=0.90,
        risk_safety_score=0.95,
        gate_passed_all=True,
        gate_audit={},
        primary_reason="All gates passed.",
        advisory_only=True,
        is_synthetic=False,
        created_at=now,
    )

    # Stale delayed snapshot captured AFTER cutoff, but as_of_timestamp BEFORE cutoff -> MUST BE IGNORED
    stale_exit = MarketSnapshot(
        id=uuid.uuid4(),
        symbol="NVDA",
        provider="massive",
        captured_at=now + timedelta(minutes=10),
        as_of_timestamp=now - timedelta(minutes=5),
        market_session="regular",
        last_price=150.0,
        data_freshness="delayed",
        delay_minutes=15,
        is_synthetic=False,
    )
    # Earliest valid matured exit (+10m, +1.0% gross, 0.10% spread)
    valid_exit_early = MarketSnapshot(
        id=uuid.uuid4(),
        symbol="NVDA",
        provider="massive",
        captured_at=now + timedelta(minutes=10),
        as_of_timestamp=now + timedelta(minutes=10),
        market_session="regular",
        last_price=101.0,
        bid_ask_spread_pct=0.10,
        data_freshness="real_time",
        delay_minutes=0,
        is_synthetic=False,
    )
    # Later exit (+30m, +5.0%) should NOT be picked over earliest matured exit
    valid_exit_late = MarketSnapshot(
        id=uuid.uuid4(),
        symbol="NVDA",
        provider="massive",
        captured_at=now + timedelta(minutes=30),
        as_of_timestamp=now + timedelta(minutes=30),
        market_session="regular",
        last_price=105.0,
        bid_ask_spread_pct=0.10,
        data_freshness="real_time",
        delay_minutes=0,
        is_synthetic=False,
    )

    # Second signal with post-dated entry snapshot (look-ahead violation!) -> MUST be no_entry_price
    art2 = NewsArticle(
        id=uuid.uuid4(),
        provider="company_ir",
        external_id="perf-audit-2",
        headline="AAPL Lookahead Signal",
        source_name="Business Wire",
        source_credibility_tier=1,
        source_credibility_score=0.95,
        published_at=now,
        ingested_at=now,
        novelty_score=0.95,
        is_recap=False,
        is_synthetic=False,
    )
    cat2 = CatalystAnalysis(
        id=uuid.uuid4(),
        article_id=art2.id,
        symbol="AAPL",
        model_name="gemini-3.5-flash-lite",
        catalyst_type="EARNINGS_BEAT_RAISE",
        direction="BULLISH",
        materiality_score=88.0,
        priced_in_assessment="FRESH_CATALYST",
        reasoning_summary="Beat.",
        llm_confidence=0.0,
        is_synthetic=False,
    )
    future_entry = MarketSnapshot(
        id=uuid.uuid4(),
        symbol="AAPL",
        provider="yahoo_finance",
        captured_at=now + timedelta(minutes=3),
        as_of_timestamp=now + timedelta(minutes=3),
        market_session="regular",
        last_price=200.0,
        data_freshness="real_time",
        delay_minutes=0,
        is_synthetic=False,
    )
    sig_future = TradingSignal(
        id=uuid.uuid4(),
        article_id=art2.id,
        catalyst_id=cat2.id,
        market_snapshot_id=future_entry.id,
        symbol="AAPL",
        signal_type="BUY",
        composite_score=86.0,
        confidence_tier="HIGH",
        risk_level="LOW",
        time_horizon="SWING_1_5D",
        credibility_score=0.95,
        novelty_score=0.95,
        reaction_score=0.85,
        volume_score=0.85,
        liquidity_score=0.90,
        risk_safety_score=0.95,
        gate_passed_all=True,
        gate_audit={},
        primary_reason="All gates passed.",
        advisory_only=True,
        is_synthetic=False,
        created_at=now,
    )

    db_session.add_all(
        [art1, cat1, entry_ok, sig_ok, stale_exit, valid_exit_early, valid_exit_late, art2, cat2, future_entry, sig_future]
    )
    await db_session.commit()

    app = create_app()

    async def override_db():
        yield db_session

    app.dependency_overrides[get_db_session] = override_db
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.get("/api/v1/signals/performance", params={"min_maturity_minutes": 5})
        assert resp.status_code == 200
        body = resp.json()
        assert body["look_ahead_guard_enforced"] is True
        assert "slippage" in body["slippage_model_note"].lower()

        by_sym = {row["symbol"]: row for row in body["recent_outcomes"]}
        # NVDA picked earliest matured valid exit ($101.0, +1.0% gross) minus 15 bps = +0.85% net
        nvda = by_sym["NVDA"]
        assert nvda["status"] == "evaluated"
        assert nvda["latest_price"] == 101.0
        assert nvda["return_pct"] == 1.0
        assert nvda["estimated_cost_bps"] == 15.0
        assert nvda["net_return_pct"] == 0.85
        assert nvda["net_directional_correct"] is True

        # AAPL post-dated entry rejected by look-ahead guard
        aapl = by_sym["AAPL"]
        assert aapl["status"] == "no_entry_price"
        assert aapl["entry_price"] is None


@pytest.mark.asyncio
async def test_discord_dispatcher_ssrf_filtering_cooldown_429_retry_and_routes(
    db_session: AsyncSession,
    redis_client: aioredis.Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    valid_url = "https://discord.com/api/webhooks/123456789012345678/SecretWebhookToken_XYZ"
    assert validate_discord_webhook_url("https://evil.example.com/api/webhooks/1/2") is None
    assert validate_discord_webhook_url("http://discord.com/api/webhooks/1/2") is None
    assert validate_discord_webhook_url(valid_url) == valid_url
    masked = mask_discord_webhook(valid_url)
    assert masked == "https://discord.com/api/webhooks/123456789012345678/***redacted***"
    assert "SecretWebhookToken_XYZ" not in masked

    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        assert str(request.url) == valid_url
        if attempts == 1:
            return httpx.Response(429, json={"retry_after": 0.5})
        return httpx.Response(204)

    settings = Settings()
    dispatcher = DiscordDispatcher(settings, transport=httpx.MockTransport(handler))
    await dispatcher.save_config(
        redis_client,
        webhook_url=valid_url,
        enabled=True,
        signal_types=["BUY", "BEARISH"],
        alert_tickers=["NVDA"],
        min_signal_score=80.0,
        include_synthetic=False,
        cooldown_seconds=900,
    )

    sig_watch = TradingSignal(
        id=uuid.uuid4(),
        article_id=uuid.uuid4(),
        catalyst_id=uuid.uuid4(),
        symbol="NVDA",
        signal_type="WATCH",
        composite_score=85.0,
        confidence_tier="HIGH",
        risk_level="LOW",
        time_horizon="SWING_1_5D",
        credibility_score=0.9,
        novelty_score=0.9,
        reaction_score=0.9,
        volume_score=0.9,
        liquidity_score=0.9,
        risk_safety_score=0.9,
        gate_passed_all=False,
        gate_audit={},
        primary_reason="Watch",
        is_synthetic=False,
    )
    assert (
        await dispatcher.dispatch_signal(
            signal=sig_watch, headline="Watch test", session=db_session, redis=redis_client
        )
    )["status"] == "skipped_verdict"

    base_kwargs = {k: v for k, v in sig_watch.__dict__.items() if k != "_sa_instance_state"}
    sig_other_ticker = TradingSignal(**{**base_kwargs, "id": uuid.uuid4(), "symbol": "MSFT", "signal_type": "BUY"})
    assert (
        await dispatcher.dispatch_signal(
            signal=sig_other_ticker, headline="Ticker filter", session=db_session, redis=redis_client
        )
    )["status"] == "skipped_ticker"

    sig_buy = TradingSignal(**{**base_kwargs, "id": uuid.uuid4(), "symbol": "NVDA", "signal_type": "BUY", "composite_score": 92.0})
    r1 = await dispatcher.dispatch_signal(
        signal=sig_buy, headline="NVIDIA Beat", session=db_session, redis=redis_client
    )
    assert r1["status"] == "queued_rate_limit"
    assert await redis_client.zcard(QUEUE_DISCORD_RETRY) == 1

    # Force retry due immediately and drain
    members = await redis_client.zrange(QUEUE_DISCORD_RETRY, 0, -1)
    await redis_client.zadd(QUEUE_DISCORD_RETRY, {members[0]: 0})
    await redis_client.delete("discord:ratelimit:until")
    drained = await dispatcher.drain_retry_queue(redis_client)
    assert drained == 1
    assert await redis_client.zcard(QUEUE_DISCORD_RETRY) == 0

    # Repeat dispatch hits cooldown deduplication
    r_dup = await dispatcher.dispatch_signal(
        signal=sig_buy, headline="NVIDIA Beat", session=db_session, redis=redis_client
    )
    assert r_dup["status"] == "suppressed_cooldown"

    # Test notification & Discord REST endpoints (point get_redis_client to test DB 15)
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:6379/15")
    get_settings.cache_clear()
    app = create_app()

    async def override_db():
        yield db_session

    app.dependency_overrides[get_db_session] = override_db
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            # SSRF URL rejected with 422
            bad_put = await client.put(
                "/api/v1/notifications/discord/config",
                json={"webhook_url": "https://attacker.example.com/hook"},
            )
            assert bad_put.status_code == 422

            # GET masks webhook token completely
            good_get = await client.get("/api/v1/notifications/discord/config")
            assert good_get.status_code == 200
            d_json = good_get.json()
            assert d_json["configured"] is True
            assert "SecretWebhookToken_XYZ" not in (d_json["webhook_masked"] or "")
            assert d_json["alert_tickers"] == ["NVDA"]

            # Register device without APNs token -> GET preferences & POST test push
            dev = DevicePushToken(
                id=uuid.uuid4(),
                device_id="ios26-sim-test-1",
                expo_push_token=None,
                ios_version="26.0",
                min_signal_score=80.0,
                signal_types=["BUY", "BEARISH"],
                alert_tickers=["NVDA"],
                watchlist_only=True,
                is_active=True,
            )
            db_session.add(dev)
            await db_session.commit()

            prefs = await client.get(
                "/api/v1/notifications/preferences",
                headers={"X-Device-ID": "ios26-sim-test-1"},
            )
            assert prefs.status_code == 200
            assert prefs.json()["alert_tickers"] == ["NVDA"]

            test_push = await client.post(
                "/api/v1/notifications/test",
                headers={"X-Device-ID": "ios26-sim-test-1"},
            )
            assert test_push.status_code == 200
            assert test_push.json()["status"] == "skipped_no_apns_token"
    finally:
        get_settings.cache_clear()
