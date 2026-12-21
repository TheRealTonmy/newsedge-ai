"""Tests for pre/post-news reaction math, risk_level/time_horizon, alert_tickers, and honest performance API."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from asgi_lifespan import LifespanManager
import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import get_db_session
from app.main import create_app
from app.models.market import MarketSnapshot
from app.models.notification import DevicePushToken
from app.models.signal import TradingSignal
from app.schemas.market import MarketSnapshotData
from app.schemas.signal import CatalystExtraction
from app.services.ingestion.synthetic import build_synthetic_replay_suite
from app.services.market.base import compute_pre_post_news_reaction
from app.services.notifications.push_dispatcher import PushDispatcher
from app.services.pipeline.stream_pipeline import StreamPipeline
from app.services.signals.signal_engine import SignalEngine


def test_compute_pre_post_news_reaction_exact_bars_and_out_of_range():
    t0 = datetime(2026, 12, 21, 15, 0, tzinfo=timezone.utc)
    bars = [
        {"ts": (t0 + timedelta(minutes=i)).timestamp(), "c": 100.0 + (0.0 if i <= 5 else 2.5), "v": 1000.0 if i <= 5 else 3000.0}
        for i in range(11)
    ]
    # News published at minute 5 -> pre_price=100.0, last_price=104.0 -> +4.0%, vol ratio=3.0x
    pre_px, post_chg, pre_v, post_v, v_ratio = compute_pre_post_news_reaction(
        bars, t0 + timedelta(minutes=5), 104.0
    )
    assert pre_px == 100.0
    assert post_chg == 4.0
    assert pre_v == 5000
    assert post_v == 15000
    assert v_ratio == 3.0

    # News published far before bar window -> honestly returns all None (no invented prices!)
    none_tuple = compute_pre_post_news_reaction(bars, t0 - timedelta(hours=3), 104.0)
    assert none_tuple == (None, None, None, None, None)


def test_signal_engine_deterministic_risk_level_and_time_horizon():
    engine = SignalEngine()
    liquid_snap = MarketSnapshotData(
        symbol="NVDA",
        provider="massive",
        captured_at=datetime.now(timezone.utc),
        market_session="regular",
        last_price=145.0,
        prev_close=140.0,
        vwap=143.5,
        atr_14=4.0,
        bid_ask_spread_pct=0.03,
        avg_daily_dollar_volume_20d=5_000_000_000.0,
        rvol=2.8,
        vol_5m_ratio=3.5,
        price_move_5m_pct=1.8,
        price_move_30m_pct=3.5,
        day_change_pct=3.57,
    )
    buy_cat = CatalystExtraction(
        catalyst_type="EARNINGS_BEAT_RAISE",
        direction="BULLISH",
        materiality_score=92.0,
        priced_in_assessment="FRESH_CATALYST",
        bullish_arguments=["Beat & raise"],
        bearish_arguments=["High multiple"],
        invalidation_conditions=["Lose VWAP"],
        reasoning_summary="Strong beat",
        llm_confidence=0.92,
    )
    buy_res = engine.evaluate(
        source_credibility_score=0.95,
        source_name="Reuters",
        novelty_score=0.98,
        is_recap=False,
        catalyst=buy_cat,
        snapshot=liquid_snap,
    )
    assert buy_res.signal_type == "BUY"
    assert buy_res.risk_level == "LOW"
    assert buy_res.time_horizon == "SWING_1_5D"
    assert "6-Gate" in buy_res.scoring_methodology

    fda_cat = CatalystExtraction(
        catalyst_type="FDA_CRL_REJECTION",
        direction="BEARISH",
        materiality_score=95.0,
        priced_in_assessment="FRESH_CATALYST",
        has_regulatory_risk=True,
        reasoning_summary="FDA CRL issued",
        llm_confidence=0.96,
    )
    fda_res = engine.evaluate(
        source_credibility_score=0.98,
        source_name="SEC EDGAR",
        novelty_score=0.99,
        is_recap=False,
        catalyst=fda_cat,
        snapshot=liquid_snap,
    )
    assert fda_res.signal_type == "BEARISH"
    assert fda_res.risk_level == "HIGH"
    assert fda_res.time_horizon == "EVENT_DRIVEN"


@pytest.mark.asyncio
async def test_push_dispatcher_alert_tickers_filter(
    db_session: AsyncSession, redis_client
):
    test_settings = Settings()
    sent_payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        body = json.loads(request.content.decode())
        sent_payloads.extend(body)
        return httpx.Response(200, json={"data": [{"status": "ok", "id": "t-1"} for _ in body]})

    # Register device filtering strictly to NVDA
    dev = DevicePushToken(
        id=uuid.uuid4(),
        device_id="ios-ticker-filter-dev",
        expo_push_token="ExponentPushToken[ticker-filter-123]",
        min_signal_score=70.0,
        signal_types=["BUY", "BEARISH"],
        alert_tickers=["NVDA"],
        watchlist_only=False,
        include_synthetic=True,
        is_active=True,
    )
    db_session.add(dev)
    await db_session.commit()

    pipeline = StreamPipeline(
        test_settings,
        push_dispatcher=PushDispatcher(test_settings, transport=httpx.MockTransport(handler)),
    )
    for ev in build_synthetic_replay_suite(run_id="alerttkr"):
        await pipeline.enqueue_raw_news(redis_client, ev)
    await pipeline.drain_all_stages(db_session, redis_client, consumer_name="alert-tkr-worker")

    # Only NVDA BUY should have fired (MRNA & RIVN BEARISH must be filtered out by alert_tickers!)
    notified_symbols = [p["data"]["symbol"] for p in sent_payloads]
    assert notified_symbols == ["NVDA"]


@pytest.mark.asyncio
async def test_signal_performance_api_honest_and_realized_return(
    db_session: AsyncSession, redis_client
):
    test_settings = Settings()
    pipeline = StreamPipeline(test_settings)
    for ev in build_synthetic_replay_suite(run_id="perf001"):
        await pipeline.enqueue_raw_news(redis_client, ev)
    await pipeline.drain_all_stages(db_session, redis_client, consumer_name="perf-worker")

    test_app = create_app()

    async def override_db():
        yield db_session

    test_app.dependency_overrides[get_db_session] = override_db

    async with LifespanManager(test_app):
        transport = ASGITransport(app=test_app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # Default live performance excludes synthetic and NEVER invents stats
            live_resp = await client.get("/api/v1/signals/performance")
            assert live_resp.status_code == 200
            live_data = live_resp.json()
            assert live_data["include_synthetic"] is False
            assert live_data["total_signals"] == 0
            assert live_data["evaluated_signals"] == 0
            for row in live_data["by_verdict"]:
                assert row["directional_hit_rate_pct"] is None
                assert row["avg_return_pct"] is None

            # Synthetic signals before any later snapshot exist -> awaiting_post_snapshot
            syn_before = (
                await client.get(
                    "/api/v1/signals/performance", params={"include_synthetic": "true"}
                )
            ).json()
            assert syn_before["total_signals"] == 7
            assert syn_before["evaluated_signals"] == 0

        # Insert a later recorded synthetic MarketSnapshot (+10m) for NVDA at $155.925 (+5.0% vs $148.50)
        later_snap = MarketSnapshot(
            id=uuid.uuid4(),
            symbol="NVDA",
            provider="synthetic_fixture",
            captured_at=datetime.now(timezone.utc) + timedelta(minutes=10),
            market_session="regular",
            last_price=155.925,
            data_freshness="synthetic",
            delay_minutes=0,
            is_synthetic=True,
            data_source_label="[SYNTHETIC TEST DATA]",
        )
        db_session.add(later_snap)
        await db_session.commit()

        async with AsyncClient(transport=transport, base_url="http://test") as client:
            syn_after = (
                await client.get(
                    "/api/v1/signals/performance", params={"include_synthetic": "true"}
                )
            ).json()
            assert syn_after["evaluated_signals"] >= 1
            buy_stats = next(r for r in syn_after["by_verdict"] if r["signal_type"] == "BUY")
            assert buy_stats["evaluated_count"] == 1
            assert buy_stats["directional_hit_rate_pct"] == 100.0
            assert abs(buy_stats["avg_return_pct"] - 5.0) < 0.05

            # Also verify signal detail includes enriched bull/bear/invalidation & pre/post fields
            nvda_sig = next(
                o
                for o in syn_after["recent_outcomes"]
                if o["symbol"] == "NVDA" and o["signal_type"] == "BUY"
            )
            detail = (await client.get(f"/api/v1/signals/{nvda_sig['signal_id']}")).json()
            assert detail["risk_level"] == "LOW"
            assert detail["time_horizon"] == "SWING_1_5D"
            assert detail["pre_news_price"] == 144.8
            assert len(detail["bullish_arguments"]) >= 1
            assert len(detail["bearish_arguments"]) >= 1
            assert len(detail["invalidation_conditions"]) >= 1
