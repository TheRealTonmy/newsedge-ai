from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

import httpx
import pytest
import redis.asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db_session
from app.main import create_app
from app.models.news import NewsArticle
from app.models.notification import DevicePushToken
from app.models.signal import CatalystAnalysis, TradingSignal
from app.services.notifications.push_dispatcher import PushDispatcher


async def _create_test_signal(
    db_session: AsyncSession,
    *,
    symbol: str = "NVDA",
    signal_type: str = "BUY",
    score: float = 88.0,
    is_synthetic: bool = False,
) -> TradingSignal:
    article = NewsArticle(
        id=uuid.uuid4(),
        provider="synthetic_fixture" if is_synthetic else "benzinga",
        external_id=f"ext-{uuid.uuid4().hex[:8]}",
        headline=f"Test catalyst for {symbol}",
        source_name="Reuters",
        source_credibility_tier=1,
        source_credibility_score=0.95,
        published_at=datetime.now(timezone.utc),
        novelty_score=0.95,
        is_synthetic=is_synthetic,
        data_source_label="[SYNTHETIC TEST DATA]" if is_synthetic else None,
    )
    db_session.add(article)
    await db_session.flush()

    catalyst = CatalystAnalysis(
        id=uuid.uuid4(),
        article_id=article.id,
        symbol=symbol,
        model_name="test",
        catalyst_type="EARNINGS_BEAT_RAISE",
        direction="BULLISH",
        materiality_score=90.0,
        priced_in_assessment="FRESH_CATALYST",
        reasoning_summary="Test catalyst.",
        llm_confidence=0.95,
        is_synthetic=is_synthetic,
    )
    db_session.add(catalyst)
    await db_session.flush()

    signal = TradingSignal(
        id=uuid.uuid4(),
        article_id=article.id,
        catalyst_id=catalyst.id,
        symbol=symbol,
        signal_type=signal_type,
        composite_score=score,
        confidence_tier="HIGH",
        credibility_score=0.95,
        novelty_score=0.95,
        reaction_score=0.90,
        volume_score=0.88,
        liquidity_score=0.95,
        risk_safety_score=0.95,
        gate_passed_all=True,
        gate_audit={},
        primary_reason="Test pass.",
        advisory_only=True,
        is_synthetic=is_synthetic,
        data_source_label="[SYNTHETIC TEST DATA]" if is_synthetic else None,
    )
    db_session.add(signal)
    await db_session.commit()
    return signal


@pytest.mark.asyncio
async def test_push_dispatcher_synthetic_isolation_cooldown_and_cleanup(
    db_session: AsyncSession, redis_client: aioredis.Redis
) -> None:
    # Device 1: opted OUT of synthetic test alerts
    dev_prod = DevicePushToken(
        id=uuid.uuid4(),
        device_id="prod-iphone-1",
        expo_push_token="ExponentPushToken[prod-1]",
        ios_version="26.0",
        min_signal_score=75.0,
        signal_types=["BUY", "BEARISH"],
        include_synthetic=False,
        is_active=True,
    )
    # Device 2: opted IN to synthetic test alerts, returns ok
    dev_syn = DevicePushToken(
        id=uuid.uuid4(),
        device_id="dev-iphone-2",
        expo_push_token="ExponentPushToken[dev-2]",
        ios_version="26.0",
        min_signal_score=75.0,
        signal_types=["BUY", "BEARISH"],
        include_synthetic=True,
        is_active=True,
    )
    # Device 3: expired token -> returns DeviceNotRegistered -> auto-deactivated
    dev_dead = DevicePushToken(
        id=uuid.uuid4(),
        device_id="dead-iphone-3",
        expo_push_token="ExponentPushToken[dead-3]",
        ios_version="26.0",
        min_signal_score=75.0,
        signal_types=["BUY", "BEARISH"],
        include_synthetic=True,
        is_active=True,
    )
    db_session.add_all([dev_prod, dev_syn, dev_dead])
    await db_session.commit()

    sent_payloads: list[dict] = []

    def expo_handler(request: httpx.Request) -> httpx.Response:
        batch = json.loads(request.content.decode())
        sent_payloads.extend(batch)
        tickets = []
        for msg in batch:
            if "dead-3" in msg["to"]:
                tickets.append(
                    {"status": "error", "details": {"error": "DeviceNotRegistered"}}
                )
            else:
                tickets.append({"status": "ok", "id": "ticket-ok-1"})
        return httpx.Response(200, json={"data": tickets})

    dispatcher = PushDispatcher(
        Settings(push_cooldown_seconds=900),
        transport=httpx.MockTransport(expo_handler),
    )

    syn_sig = await _create_test_signal(db_session, symbol="NVDA", is_synthetic=True)
    deliveries = await dispatcher.dispatch_signal(
        signal=syn_sig,
        headline="Synthetic NVDA Beat",
        session=db_session,
        redis=redis_client,
    )
    assert len(deliveries) == 2
    # Production opted-out device MUST NOT receive synthetic push
    assert all("prod-1" not in p["to"] for p in sent_payloads)
    # Synthetic push title MUST carry [SYNTHETIC TEST] prefix and time-sensitive level
    assert any(p["title"].startswith("[SYNTHETIC TEST] BUY") for p in sent_payloads)
    assert all(p["interruptionLevel"] == "time-sensitive" for p in sent_payloads)

    # Dead token MUST be deactivated
    refreshed_dead = (
        await db_session.execute(
            select(DevicePushToken).where(DevicePushToken.device_id == "dead-iphone-3")
        )
    ).scalar_one()
    assert refreshed_dead.is_active is False

    # Second identical signal within 15m cooldown MUST be suppressed
    syn_sig_2 = await _create_test_signal(db_session, symbol="NVDA", is_synthetic=True)
    deliveries_2 = await dispatcher.dispatch_signal(
        signal=syn_sig_2,
        headline="Second NVDA Beat",
        session=db_session,
        redis=redis_client,
    )
    assert len(deliveries_2) == 1
    assert deliveries_2[0].status == "suppressed_cooldown"


@pytest.mark.asyncio
async def test_dev_replay_locked_when_disabled(
    db_session: AsyncSession, monkeypatch
) -> None:
    monkeypatch.setenv("ALLOW_SYNTHETIC_REPLAY", "false")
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
        monkeypatch.setenv("ALLOW_SYNTHETIC_REPLAY", "true")
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_rate_limiter_returns_429(
    db_session: AsyncSession, monkeypatch
) -> None:
    monkeypatch.setenv("RATE_LIMIT_REQUESTS_PER_MINUTE", "2")
    get_settings.cache_clear()
    try:
        app = create_app()

        async def override_db():
            yield db_session

        app.dependency_overrides[get_db_session] = override_db
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            headers = {"X-Device-ID": "rate-limit-check-device"}
            r1 = await client.get("/api/v1/tickers", headers=headers)
            r2 = await client.get("/api/v1/tickers", headers=headers)
            r3 = await client.get("/api/v1/tickers", headers=headers)
            assert r1.status_code == 200
            assert r2.status_code == 200
            assert r3.status_code == 429
    finally:
        monkeypatch.setenv("RATE_LIMIT_REQUESTS_PER_MINUTE", "1000")
        get_settings.cache_clear()
