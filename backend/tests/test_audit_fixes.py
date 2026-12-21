"""Regression tests verifying every P0, P1, and P2 remediation from audit_report.md."""

from __future__ import annotations

import asyncio
import inspect
import time
from datetime import datetime, timezone
from typing import Any

import httpx
import pytest
import redis.asyncio as aioredis
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.websockets import WebSocketDisconnect

from app.api.routes.ws import _matches_subscription
from app.core.config import Settings, get_settings
from app.core.database import get_db_session
from app.core.redis import STREAM_NEWS_RAW, xadd_event
from app.main import create_app
from app.models.market import Ticker
from app.models.signal import TradingSignal
from app.schemas.market import MarketSnapshotData
from app.schemas.news import RawNewsEvent
from app.schemas.signal import SCORING_METHODOLOGY_DOC, CatalystExtraction
from app.services.ai.base import AIQuotaDeferredError, SYSTEM_PROMPT
from app.services.ai.catalyst_analyzer import CatalystAnalyzer
from app.services.ai.gemini_provider import GeminiAIProvider
from app.services.ingestion.base import NewsProviderAdapter
from app.services.ingestion.company_ir import CompanyIRWireAdapter
from app.services.ingestion.financial_rss import FinancialRssAdapter
from app.services.ingestion.orchestrator import IngestionOrchestrator
from app.services.pipeline.stream_pipeline import StreamPipeline
from app.services.processing.deduplicator import (
    NewsDeduplicator,
    detect_recap_headline,
    score_source_credibility,
)
from app.services.processing.ticker_extractor import TickerExtractor
from app.services.quota.quota_manager import QuotaManager
from app.services.signals.signal_engine import SignalEngine


def _snapshot(**overrides: Any) -> MarketSnapshotData:
    defaults: dict[str, Any] = dict(
        symbol="NVDA",
        provider="yahoo_finance",
        captured_at=datetime.now(timezone.utc),
        market_session="regular",
        last_price=148.50,
        prev_close=143.60,
        vwap=146.40,
        atr_14=4.20,
        bid_price=148.48,
        ask_price=148.52,
        bid_ask_spread_pct=0.027,
        day_volume=48_500_000,
        avg_daily_volume_20d=35_000_000,
        avg_daily_dollar_volume_20d=5_000_000_000.0,
        rvol=2.6,
        vol_5m_ratio=3.4,
        price_move_5m_pct=1.8,
        price_move_30m_pct=3.1,
        day_change_pct=3.41,
        post_news_price_change_pct=1.9,
        data_freshness="real_time",
        delay_minutes=0,
        is_synthetic=False,
    )
    defaults.update(overrides)
    return MarketSnapshotData(**defaults)


def _catalyst(**overrides: Any) -> CatalystExtraction:
    defaults: dict[str, Any] = dict(
        catalyst_type="EARNINGS_BEAT_RAISE",
        direction="BULLISH",
        materiality_score=90.0,
        priced_in_assessment="FRESH_CATALYST",
        has_dilution_risk=False,
        has_regulatory_risk=False,
        has_going_concern_risk=False,
        key_facts=["Record revenue"],
        risk_factors=[],
        reasoning_summary="Strong beat and raise.",
    )
    defaults.update(overrides)
    return CatalystExtraction(**defaults)


# ---------------------------------------------------------------------------
# P0-1: Optional Bearer Auth, Production Replay Lock, CORS Credentials
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p0_1_bearer_auth_enforced_except_health_and_ws(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("API_AUTH_TOKEN", "super-secret-token-xyz")
    get_settings.cache_clear()
    try:
        app = create_app()

        async def override_db():
            yield db_session

        app.dependency_overrides[get_db_session] = override_db

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            # /api/v1/health remains open for liveness probes
            health = await client.get("/api/v1/health")
            assert health.status_code == 200

            # Protected REST endpoints reject missing or wrong Bearer token
            for path in (
                "/api/v1/signals",
                "/api/v1/news",
                "/api/v1/tickers",
                "/api/v1/monitoring/dashboard",
            ):
                r_no_auth = await client.get(path)
                assert r_no_auth.status_code == 401, path
                r_bad = await client.get(path, headers={"Authorization": "Bearer wrong"})
                assert r_bad.status_code == 401, path
                r_ok = await client.get(
                    path, headers={"Authorization": "Bearer super-secret-token-xyz"}
                )
                assert r_ok.status_code == 200, path

        # WebSocket enforces token via ?token= or Authorization header
        with TestClient(app) as tc:
            with pytest.raises(WebSocketDisconnect) as exc_no_tok:
                with tc.websocket_connect("/ws/v1/stream"):
                    pass
            assert exc_no_tok.value.code == 1008

            with pytest.raises(WebSocketDisconnect) as exc_bad_tok:
                with tc.websocket_connect("/ws/v1/stream?token=wrong"):
                    pass
            assert exc_bad_tok.value.code == 1008

            with tc.websocket_connect("/ws/v1/stream?token=super-secret-token-xyz") as ws:
                ready = ws.receive_json()
                assert ready["event"] == "connection.ready"

            with tc.websocket_connect(
                "/ws/v1/stream",
                headers={"Authorization": "Bearer super-secret-token-xyz"},
            ) as ws:
                ready = ws.receive_json()
                assert ready["event"] == "connection.ready"
    finally:
        monkeypatch.delenv("API_AUTH_TOKEN", raising=False)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_p0_1_dev_replay_blocked_in_production(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("ALLOW_SYNTHETIC_REPLAY", "true")
    get_settings.cache_clear()
    try:
        app = create_app()

        async def override_db():
            yield db_session

        app.dependency_overrides[get_db_session] = override_db
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post("/api/v1/dev/replay")
            assert resp.status_code == 403
    finally:
        monkeypatch.setenv("ENVIRONMENT", "development")
        get_settings.cache_clear()


def test_p0_1_cors_credentials_disabled_for_wildcard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORS_ORIGINS", '["*"]')
    get_settings.cache_clear()
    try:
        app_wild = create_app()
        cors_wild = next(m for m in app_wild.user_middleware if m.cls is CORSMiddleware)
        assert cors_wild.kwargs["allow_credentials"] is False

        monkeypatch.setenv("CORS_ORIGINS", '["https://app.newsedge.example"]')
        get_settings.cache_clear()
        app_explicit = create_app()
        cors_explicit = next(m for m in app_explicit.user_middleware if m.cls is CORSMiddleware)
        assert cors_explicit.kwargs["allow_credentials"] is True
    finally:
        monkeypatch.delenv("CORS_ORIGINS", raising=False)
        get_settings.cache_clear()


# ---------------------------------------------------------------------------
# P0-2: Cross-Article Conflicting-News Guard (24h Same-Ticker Risk Check)
# ---------------------------------------------------------------------------


def test_p0_2_signal_engine_conflicting_bearish_guard() -> None:
    engine = SignalEngine()

    # Severe conflict (dilution / regulatory / going-concern) -> AVOID
    res_severe = engine.evaluate(
        source_credibility_score=0.96,
        source_name="Reuters",
        novelty_score=0.98,
        is_recap=False,
        catalyst=_catalyst(),
        snapshot=_snapshot(),
        conflicting_bearish_reasons=["BEARISH (DILUTION_OFFERING: dilution)"],
    )
    assert res_severe.signal_type == "AVOID"
    assert res_severe.gate_passed_all is False
    assert res_severe.gate_audit["risk_safety"].passed is False
    assert res_severe.risk_safety_score <= 0.25
    assert res_severe.risk_level == "HIGH"
    assert "DILUTION_OFFERING" in res_severe.gate_audit["risk_safety"].detail
    assert "conflicting" in res_severe.primary_reason.lower()

    # Non-severe bearish conflict -> WATCH (never BUY)
    res_watch = engine.evaluate(
        source_credibility_score=0.96,
        source_name="Reuters",
        novelty_score=0.98,
        is_recap=False,
        catalyst=_catalyst(),
        snapshot=_snapshot(),
        conflicting_bearish_reasons=["BEARISH (EARNINGS_MISS_CUT: bearish)"],
    )
    assert res_watch.signal_type == "WATCH"
    assert res_watch.gate_audit["risk_safety"].passed is False
    assert res_watch.risk_safety_score <= 0.25
    assert "EARNINGS_MISS_CUT" in res_watch.primary_reason


@pytest.mark.asyncio
async def test_p0_2_stream_pipeline_blocks_buy_after_recent_dilution_signal(
    db_session: AsyncSession, redis_client: aioredis.Redis
) -> None:
    settings = Settings(gemini_api_key="test-key", gemini_max_batch_size=1)
    call_idx = 0

    async def mock_gemini(_model: str, _prompt: str, _schema: dict[str, Any]) -> tuple[str, int]:
        nonlocal call_idx
        call_idx += 1
        if call_idx == 1:
            return (
                CatalystExtraction(
                    catalyst_type="DILUTION_OFFERING",
                    direction="BEARISH",
                    materiality_score=88.0,
                    priced_in_assessment="FRESH_CATALYST",
                    has_dilution_risk=True,
                    reasoning_summary="Secondary stock offering filed.",
                ).model_dump_json(),
                300,
            )
        return _catalyst().model_dump_json(), 300

    class _StubMarket:
        async def fetch_ticker_snapshot(self, symbol: str, redis=None, reference_time=None):
            return _snapshot(symbol=symbol)

    pipeline = StreamPipeline(
        settings,
        market_client=_StubMarket(),
        catalyst_analyzer=CatalystAnalyzer(
            settings, provider=GeminiAIProvider(settings, generate_fn=mock_gemini)
        ),
    )

    now = datetime.now(timezone.utc)
    dilution_ev = RawNewsEvent(
        provider="sec_edgar",
        external_id="sec-s3-conflict-1",
        url="https://www.sec.gov/conflict-1",
        headline="SEC Form S-3: $NVDA — NVIDIA CORP Shelf Registration Offering",
        source_name="SEC EDGAR",
        importance_rank=5,
        provider_tickers=["NVDA"],
        published_at=now,
    )
    await pipeline.enqueue_raw_news(redis_client, dilution_ev)
    s1 = await pipeline.drain_all_stages(db_session, redis_client)
    assert s1["signals_generated"] == 1

    bullish_ev = RawNewsEvent(
        provider="company_ir",
        external_id="ir-bull-conflict-2",
        url="https://ir.nvidia.example/conflict-2",
        headline="NVIDIA ($NVDA) Announces Record Quarterly Data Center Revenue Beat",
        source_name="Business Wire",
        importance_rank=5,
        provider_tickers=["NVDA"],
        published_at=now,
    )
    await pipeline.enqueue_raw_news(redis_client, bullish_ev)
    s2 = await pipeline.drain_all_stages(db_session, redis_client)
    assert s2["signals_generated"] == 1

    sigs = (
        await db_session.execute(
            select(TradingSignal)
            .where(TradingSignal.symbol == "NVDA")
            .order_by(TradingSignal.created_at.asc())
        )
    ).scalars().all()
    assert len(sigs) == 2
    assert sigs[0].signal_type == "BEARISH"
    assert sigs[1].signal_type == "AVOID"
    assert sigs[1].gate_audit["risk_safety"]["passed"] is False
    assert "DILUTION_OFFERING" in sigs[1].primary_reason


# ---------------------------------------------------------------------------
# P0-3: Gate 3 Closed Market, Missing Bars, Flat Tape, Post-News & Priced-In
# ---------------------------------------------------------------------------


def test_p0_3_gate3_closed_market_missing_bars_flat_tape_post_news_and_priced_in() -> None:
    engine = SignalEngine()

    # 1. Closed market (live non-synthetic) -> Gate 3 fails, never BUY
    res_closed = engine.evaluate(
        source_credibility_score=0.98,
        source_name="SEC EDGAR",
        novelty_score=0.99,
        is_recap=False,
        catalyst=_catalyst(),
        snapshot=_snapshot(market_session="closed", is_synthetic=False),
    )
    assert res_closed.signal_type == "WATCH"
    assert res_closed.gate_audit["reaction"].passed is False
    assert res_closed.reaction_score <= 0.40
    assert "closed" in res_closed.gate_audit["reaction"].detail.lower()

    # 2. Missing intraday bars (all None) -> Gate 3 fails, reaction_score == 0.25
    res_nobars = engine.evaluate(
        source_credibility_score=0.98,
        source_name="Reuters",
        novelty_score=0.98,
        is_recap=False,
        catalyst=_catalyst(),
        snapshot=_snapshot(
            price_move_5m_pct=None,
            price_move_30m_pct=None,
            post_news_price_change_pct=None,
        ),
    )
    assert res_nobars.signal_type == "WATCH"
    assert res_nobars.gate_audit["reaction"].passed is False
    assert res_nobars.reaction_score == 0.25

    # 3. Flat 0.0% tape -> Gate 3 fails (never BUY!)
    res_flat = engine.evaluate(
        source_credibility_score=0.98,
        source_name="Reuters",
        novelty_score=0.98,
        is_recap=False,
        catalyst=_catalyst(),
        snapshot=_snapshot(
            price_move_5m_pct=0.0,
            price_move_30m_pct=0.0,
            post_news_price_change_pct=None,
        ),
    )
    assert res_flat.signal_type == "WATCH"
    assert res_flat.gate_audit["reaction"].passed is False

    # 4. Negative post_news_price_change_pct <= -1.0% -> Gate 3 fails
    res_neg_post = engine.evaluate(
        source_credibility_score=0.98,
        source_name="Reuters",
        novelty_score=0.98,
        is_recap=False,
        catalyst=_catalyst(),
        snapshot=_snapshot(post_news_price_change_pct=-1.4, price_move_5m_pct=0.5),
    )
    assert res_neg_post.signal_type == "WATCH"
    assert res_neg_post.gate_audit["reaction"].passed is False

    # 5. Post-news sell-the-news (<= -2.0% on RVOL >= 1.5) -> AVOID
    res_stn = engine.evaluate(
        source_credibility_score=0.98,
        source_name="Reuters",
        novelty_score=0.98,
        is_recap=False,
        catalyst=_catalyst(),
        snapshot=_snapshot(post_news_price_change_pct=-2.4, rvol=1.7, price_move_5m_pct=-0.5),
    )
    assert res_stn.signal_type == "AVOID"
    assert "sell-the-news" in res_stn.primary_reason.lower()

    # 6. PARTIALLY_PRICED_IN + extended run (day > 12% or 30m > 10%) -> Gate 3 fails
    res_priced = engine.evaluate(
        source_credibility_score=0.98,
        source_name="Reuters",
        novelty_score=0.98,
        is_recap=False,
        catalyst=_catalyst(priced_in_assessment="PARTIALLY_PRICED_IN"),
        snapshot=_snapshot(day_change_pct=14.2, price_move_30m_pct=8.0, post_news_price_change_pct=1.2),
    )
    assert res_priced.signal_type == "WATCH"
    assert res_priced.gate_audit["reaction"].passed is False

    # 7. Constructive live tape -> passes all 6 gates and emits BUY
    res_buy = engine.evaluate(
        source_credibility_score=0.98,
        source_name="Reuters",
        novelty_score=0.98,
        is_recap=False,
        catalyst=_catalyst(),
        snapshot=_snapshot(
            market_session="regular",
            post_news_price_change_pct=0.8,
            price_move_5m_pct=0.9,
            price_move_30m_pct=1.5,
        ),
    )
    assert res_buy.signal_type == "BUY"
    assert res_buy.gate_audit["reaction"].passed is True


# ---------------------------------------------------------------------------
# P0-4: Authoritative SEC Auto-Upsert, Cached Extractor & Roundup Guard
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p0_4_sec_auto_upsert_cached_extractor_and_roundup_guard(
    db_session: AsyncSession, redis_client: aioredis.Redis
) -> None:
    settings = Settings()
    pipeline = StreamPipeline(settings)

    # Confirm CPRT is NOT in the initial seeded universe
    assert await db_session.get(Ticker, "CPRT") is None

    now = datetime.now(timezone.utc)
    sec_event = RawNewsEvent(
        provider="sec_edgar",
        external_id="sec-8k-cprt-001",
        url="https://www.sec.gov/Archives/edgar/data/900075/000090007526000001-index.htm",
        headline="SEC Form 8-K: $CPRT — 8-K - COPART INC (0000900075) (Filer) [Item 2.02 (Earnings / Results of Operations)]",
        source_name="SEC EDGAR",
        importance_rank=5,
        provider_tickers=["CPRT"],
        published_at=now,
    )
    await pipeline.enqueue_raw_news(redis_client, sec_event)
    summary = await pipeline.drain_all_stages(db_session, redis_client)
    assert summary["deduped_articles"] == 1
    assert summary["enriched_items"] == 1

    # Verify CPRT was auto-upserted with zero invented prices/market_cap
    cprt_row = await db_session.get(Ticker, "CPRT")
    assert cprt_row is not None
    assert cprt_row.exchange == "US"
    assert cprt_row.market_cap is None
    assert "COPART" in cprt_row.company_name.upper()

    # Verify cached TickerExtractor is reused without recompilation on subsequent call
    ext1 = await pipeline._get_ticker_extractor(db_session)
    ext2 = await pipeline._get_ticker_extractor(db_session)
    assert ext1 is ext2
    assert "CPRT" in ext1.by_symbol

    # Verify multi-stock non-SEC roundup (4+ tickers) downgrades all roles to 'mentioned'
    roundup = RawNewsEvent(
        provider="financial_rss",
        external_id="rss-roundup-4",
        headline="$NVDA, $AAPL, $MSFT, and $AMD Lead Tech Sector Movers Today",
        source_name="MarketWatch",
        published_at=now,
    )
    extracted = ext1.extract(roundup)
    assert len(extracted) >= 4
    assert all(t.role == "mentioned" for t in extracted)


# ---------------------------------------------------------------------------
# P1-1: Stream Maxlen, Pre-Enqueue Dedup & Parallel Ingestion
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p1_1_stream_maxlen_pre_enqueue_dedup_and_parallel_polling(
    redis_client: aioredis.Redis,
) -> None:
    # 1. Verify default maxlen on xadd_event is 5000
    sig = inspect.signature(xadd_event)
    assert sig.parameters["maxlen"].default == 5000

    # 2. Verify enqueue_raw_news skips already-seen non-synthetic items
    pipeline = StreamPipeline(Settings())
    ev = RawNewsEvent(
        provider="financial_rss",
        external_id="rss-seen-001",
        headline="NVIDIA Launches New Architecture",
        source_name="CNBC",
        published_at=datetime.now(timezone.utc),
        is_synthetic=False,
    )
    await redis_client.set("dedup:ext:financial_rss:rss-seen-001", "1", ex=3600)
    entry_id = await pipeline.enqueue_raw_news(redis_client, ev)
    assert entry_id == ""
    assert await redis_client.xlen(STREAM_NEWS_RAW) == 0

    # 3. Verify IngestionOrchestrator polls providers concurrently and preserves failover_ok
    class _SlowAdapter(NewsProviderAdapter):
        def __init__(self, name: str, delay: float, should_fail: bool = False) -> None:
            self.provider_name = name
            self.delay = delay
            self.should_fail = should_fail

        @property
        def is_configured(self) -> bool:
            return True

        async def fetch_latest(self, cursor: str | None = None):
            await asyncio.sleep(self.delay)
            if self.should_fail:
                raise RuntimeError("boom")
            return [
                RawNewsEvent(
                    provider=self.provider_name,
                    external_id=f"{self.provider_name}-1",
                    headline="Parallel test item",
                    source_name=self.provider_name,
                    published_at=datetime.now(timezone.utc),
                )
            ], cursor

    orch = IngestionOrchestrator(
        providers=[
            _SlowAdapter("p0", 0.15, should_fail=True),
            _SlowAdapter("p1", 0.15),
            _SlowAdapter("p2", 0.15),
        ]
    )
    t0 = time.monotonic()
    events, statuses = await orch.poll_once()
    elapsed = time.monotonic() - t0
    assert elapsed < 0.35  # 3 x 0.15s sequentially would be >= 0.45s
    assert len(events) == 2
    assert statuses["p0"] == "error:CLOSED"
    assert statuses["p1"] == "failover_ok:1"
    assert statuses["p2"] == "failover_ok:1"

    # 4. Verify FinancialRssAdapter and CompanyIRWireAdapter fetch sub-feeds concurrently
    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><item>
      <title>Test Item</title><link>https://example.com/1</link>
      <guid>g-1</guid><pubDate>Mon, 21 Dec 2026 02:00:00 GMT</pubDate>
    </item></channel></rss>"""

    class _SlowTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            await asyncio.sleep(0.08)
            return httpx.Response(200, text=rss_xml)

    rss_adapter = FinancialRssAdapter(Settings(), transport=_SlowTransport())
    t1 = time.monotonic()
    rss_events, _ = await rss_adapter.fetch_latest()
    assert time.monotonic() - t1 < 0.30  # 5 feeds x 0.08s = 0.40s sequentially
    assert len(rss_events) == 5

    ir_adapter = CompanyIRWireAdapter(Settings(), transport=_SlowTransport())
    t2 = time.monotonic()
    ir_events, _ = await ir_adapter.fetch_latest()
    assert time.monotonic() - t2 < 0.25  # 4 feeds x 0.08s = 0.32s sequentially
    assert len(ir_events) == 4


# ---------------------------------------------------------------------------
# P1-2: Opinion/Pundit Recap Patterns, Tier-3 Demotion & Cross-Company L2 Guard
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p1_2_opinion_recap_patterns_tier3_and_cross_company_cluster_separation(
    db_session: AsyncSession, redis_client: aioredis.Redis
) -> None:
    # 1. Opinion / pundit / listicle headlines caught as recaps
    opinion_headlines = [
        "Jim Cramer Says NVIDIA Is Still a Winner",
        "Is This Semiconductor Stock a No-Brainer Buy Right Now?",
        "Value Trap Alert: Should You Buy Intel?",
        "Top 5 Stocks to Buy in Stock Market Today",
        "Apple Price Prediction: What Wall Street Thinks for 2027",
        "3 Reasons to Buy Microsoft and 2 Reasons to Sell",
        "Is It a Buy After Q4 Results?",
    ]
    for hl in opinion_headlines:
        assert detect_recap_headline(hl) is True, hl

    # 2. Opinion outlets demoted to Tier-3 (0.55 < Gate 1 0.75)
    for outlet in ("Seeking Alpha", "Zacks", "Motley Fool", "InvestorPlace", "24/7 Wall St."):
        tier, score = score_source_credibility(outlet, provider="financial_rss")
        assert tier == 3, outlet
        assert score == 0.55, outlet

    # 3. Cross-company boilerplate SEC 8-Ks MUST NOT merge into the same cluster
    dedup = NewsDeduplicator()
    now = datetime.now(timezone.utc)
    ev_a = RawNewsEvent(
        provider="sec_edgar",
        external_id="sec-8k-co-a",
        url="https://www.sec.gov/Archives/edgar/data/1045810/a-index.htm",
        headline="SEC Form 8-K: $NVDA — 8-K - NVIDIA CORP (0001045810) (Filer) [Item 2.02 (Earnings / Results of Operations)]",
        source_name="SEC EDGAR",
        provider_tickers=["NVDA"],
        published_at=now,
    )
    ev_b = RawNewsEvent(
        provider="sec_edgar",
        external_id="sec-8k-co-b",
        url="https://www.sec.gov/Archives/edgar/data/320193/b-index.htm",
        headline="SEC Form 8-K: $AAPL — 8-K - APPLE INC (0000320193) (Filer) [Item 2.02 (Earnings / Results of Operations)]",
        source_name="SEC EDGAR",
        provider_tickers=["AAPL"],
        published_at=now,
    )
    res_a = await dedup.evaluate(ev_a, db_session, redis_client)
    res_b = await dedup.evaluate(ev_b, db_session, redis_client)
    assert res_a.is_near_duplicate is False
    assert res_b.is_near_duplicate is False
    assert res_a.story_cluster_id != res_b.story_cluster_id
    assert res_b.novelty_score > 0.90

    # Also test non-SEC identical-template headlines with disjoint explicit tickers
    ev_c = RawNewsEvent(
        provider="financial_rss",
        external_id="rss-tpl-1",
        url="https://example.com/tpl-1",
        headline="$MSFT Reports Quarterly Financial Results and Raises Full-Year Guidance",
        source_name="Business Wire",
        provider_tickers=["MSFT"],
        published_at=now,
    )
    ev_d = RawNewsEvent(
        provider="financial_rss",
        external_id="rss-tpl-2",
        url="https://example.com/tpl-2",
        headline="$AMD Reports Quarterly Financial Results and Raises Full-Year Guidance",
        source_name="Business Wire",
        provider_tickers=["AMD"],
        published_at=now,
    )
    res_c = await dedup.evaluate(ev_c, db_session, redis_client)
    res_d = await dedup.evaluate(ev_d, db_session, redis_client)
    assert res_c.story_cluster_id != res_d.story_cluster_id
    assert res_d.is_near_duplicate is False


# ---------------------------------------------------------------------------
# P1-3: Atomic Redis Lua Quota Reservation & Upstream Auth-Error Cooldown
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p1_3_atomic_lua_quota_concurrency_and_auth_error_cooldown(
    redis_client: aioredis.Redis,
) -> None:
    quota = QuotaManager(redis_client)

    # Fire 10 concurrent reservations against rpm_limit=3, rpd_limit=3 -> EXACTLY 3 allowed
    decisions = await asyncio.gather(
        *(
            quota.check_and_reserve(
                provider="gemini",
                rpm_limit=3,
                tpm_limit=250_000,
                rpd_limit=3,
                estimated_tokens=500,
            )
            for _ in range(10)
        )
    )
    allowed_count = sum(1 for d in decisions if d.allowed)
    denied_count = sum(1 for d in decisions if not d.allowed)
    assert allowed_count == 3
    assert denied_count == 7

    # Reset quota and test upstream auth error cooldown
    await quota.reset_provider_quota_for_window("gemini")
    calls = 0

    async def mock_auth_fail(_model: str, _prompt: str, _schema: dict[str, Any]):
        nonlocal calls
        calls += 1
        raise RuntimeError("400 INVALID_ARGUMENT: API_KEY_INVALID - API key not valid.")

    settings = Settings(gemini_api_key="bad-key", gemini_model="gemini-3.5-flash-lite")
    analyzer = CatalystAnalyzer(
        settings, provider=GeminiAIProvider(settings, generate_fn=mock_auth_fail)
    )

    with pytest.raises(AIQuotaDeferredError) as exc1:
        await analyzer.analyze(
            symbol="NVDA",
            headline="NVIDIA Announces Next-Gen Chip",
            teaser="Official press release.",
            body="Full release.",
            source_name="Business Wire",
            novelty_score=0.95,
            is_recap=False,
            snapshot=None,
            redis=redis_client,
        )
    assert exc1.value.reason == "auth_error"
    assert exc1.value.retry_at_epoch >= time.time() + 250
    assert calls == 1

    # Second call during 300s cooldown defers immediately WITHOUT calling upstream again
    with pytest.raises(AIQuotaDeferredError) as exc2:
        await analyzer.analyze(
            symbol="AAPL",
            headline="Apple Launches New Hardware Line",
            teaser="Official release.",
            body="Full release.",
            source_name="Business Wire",
            novelty_score=0.95,
            is_recap=False,
            snapshot=None,
            redis=redis_client,
        )
    assert exc2.value.reason == "auth_error"
    assert calls == 1  # Zero upstream spam during cooldown!


# ---------------------------------------------------------------------------
# P2-1: Transparent Dual Scoring Methodology & Default llm_confidence
# ---------------------------------------------------------------------------


def test_p2_1_dual_scoring_methodology_and_optional_llm_confidence() -> None:
    assert "6-Gate" in SCORING_METHODOLOGY_DOC
    assert "18%" in SCORING_METHODOLOGY_DOC
    assert "Bearish Severity Score" in SCORING_METHODOLOGY_DOC
    assert "30%" in SCORING_METHODOLOGY_DOC
    assert "Max(Reaction, Volume)" in SCORING_METHODOLOGY_DOC

    # CatalystExtraction no longer requires llm_confidence and defaults to 0.0
    ext = CatalystExtraction(
        catalyst_type="CONTRACT_PARTNERSHIP",
        direction="BULLISH",
        materiality_score=78.0,
        priced_in_assessment="FRESH_CATALYST",
        reasoning_summary="Verified enterprise contract.",
    )
    assert ext.llm_confidence == 0.0
    assert "Do NOT invent probability or confidence percentages" in SYSTEM_PROMPT


# ---------------------------------------------------------------------------
# P2-2: WebSocket Ticker-Filter Leak & Inbound Frame Size Cap
# ---------------------------------------------------------------------------


def test_p2_2_ws_tickerless_news_filtered_and_frame_cap() -> None:
    sub = {"tickers": {"NVDA"}, "signal_types": set(), "include_synthetic": False}

    # Tickerless news MUST NOT leak into a ticker-filtered subscription
    tickerless_news = {
        "event": "news.created",
        "data": {"id": "n-1", "is_synthetic": False, "tickers": []},
    }
    assert _matches_subscription(tickerless_news, sub) is False

    matching_news = {
        "event": "news.created",
        "data": {"id": "n-2", "is_synthetic": False, "tickers": [{"symbol": "NVDA"}]},
    }
    assert _matches_subscription(matching_news, sub) is True

    # Oversized (> 4096 bytes) inbound WS frame is ignored cleanly and session stays alive
    app = create_app()
    with TestClient(app) as tc:
        with tc.websocket_connect("/ws/v1/stream") as ws:
            ready = ws.receive_json()
            assert ready["event"] == "connection.ready"

            ws.send_text("x" * 5000)
            ws.send_json({"action": "ping"})
            pong = ws.receive_json()
            assert pong["event"] == "pong"


@pytest.mark.asyncio
async def test_synthetic_cluster_isolation_from_live_news(
    db_session: AsyncSession, redis_client: aioredis.Redis
) -> None:
    dedup = NewsDeduplicator()
    now = datetime.now(timezone.utc)
    syn_ev = RawNewsEvent(
        provider="synthetic_fixture",
        external_id="syn-iso-1",
        url="https://example.invalid/syn-iso-1",
        headline="[SYNTHETIC TEST DATA] NVIDIA ($NVDA) Reports Record Q3 Revenue Beat and Raises Full-Year Guidance",
        source_name="Reuters (Synthetic Fixture)",
        provider_tickers=["NVDA"],
        published_at=now,
        is_synthetic=True,
    )
    live_ev = RawNewsEvent(
        provider="company_ir",
        external_id="live-iso-1",
        url="https://ir.nvidia.example/live-iso-1",
        headline="NVIDIA ($NVDA) Reports Record Q3 Revenue Beat and Raises Full-Year Guidance",
        source_name="Reuters",
        provider_tickers=["NVDA"],
        published_at=now,
        is_synthetic=False,
    )
    res_syn = await dedup.evaluate(syn_ev, db_session, redis_client)
    res_live = await dedup.evaluate(live_ev, db_session, redis_client)
    assert res_live.is_near_duplicate is False
    assert res_live.story_cluster_id != res_syn.story_cluster_id
    assert res_live.novelty_score > 0.90

