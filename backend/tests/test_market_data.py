from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest
import redis.asyncio as aioredis

from app.core.config import Settings
from app.services.market.massive_client import (
    MassiveMarketDataClient,
    build_synthetic_snapshot,
    compute_atr_14,
    compute_spread_pct,
    determine_market_session,
)


def test_market_session_and_math_helpers() -> None:
    # Wednesday 15:30 UTC == 10:30 EST (regular hours, 60 min elapsed)
    regular_dt = datetime(2026, 12, 16, 15, 30, tzinfo=timezone.utc)
    session, elapsed = determine_market_session(regular_dt)
    assert session == "regular"
    assert abs(elapsed - 60.0) < 0.1

    # Wednesday 13:00 UTC == 08:00 EST (pre-market)
    pre_dt = datetime(2026, 12, 16, 13, 0, tzinfo=timezone.utc)
    assert determine_market_session(pre_dt)[0] == "pre_market"

    # Wednesday 22:00 UTC == 17:00 EST (after-hours)
    after_dt = datetime(2026, 12, 16, 22, 0, tzinfo=timezone.utc)
    assert determine_market_session(after_dt)[0] == "after_hours"

    # Saturday -> closed
    weekend_dt = datetime(2026, 12, 19, 16, 0, tzinfo=timezone.utc)
    assert determine_market_session(weekend_dt)[0] == "closed"

    assert compute_spread_pct(100.0, 100.05) == pytest.approx(0.05, rel=1e-2)
    assert compute_spread_pct(None, 100.0) is None

    bars = [{"h": 102 + i, "l": 98 + i, "c": 100 + i} for i in range(16)]
    atr = compute_atr_14(bars)
    assert atr is not None and atr == pytest.approx(4.0, rel=1e-2)


@pytest.mark.asyncio
async def test_massive_returns_none_when_unconfigured() -> None:
    settings = Settings(massive_api_key=None)
    client = MassiveMarketDataClient(settings)
    snap = await client.fetch_ticker_snapshot("NVDA")
    assert snap is None


@pytest.mark.asyncio
async def test_massive_snapshot_parsing_and_caching(redis_client: aioredis.Redis) -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        assert request.headers.get("Authorization") == "Bearer test-massive-key"
        path = request.url.path
        if "/v2/snapshot/" in path:
            return httpx.Response(
                200,
                json={
                    "ticker": {
                        "ticker": "NVDA",
                        "todaysChangePerc": 3.5,
                        "day": {"o": 144.0, "h": 149.0, "l": 143.5, "c": 148.5, "vw": 146.5, "v": 20_000_000},
                        "prevDay": {"c": 143.48},
                        "lastTrade": {"p": 148.5},
                        "lastQuote": {"p": 148.48, "P": 148.52},
                    }
                },
            )
        if "/range/1/day/" in path:
            daily = [{"h": 146.0, "l": 141.0, "c": 143.0, "vw": 143.5, "v": 40_000_000} for _ in range(20)]
            return httpx.Response(200, json={"results": daily})
        if "/range/1/minute/" in path:
            mins = [{"c": 144.0, "v": 100_000} for _ in range(25)]
            mins.extend([{"c": 148.5, "v": 400_000} for _ in range(5)])
            return httpx.Response(200, json={"results": mins})
        return httpx.Response(404)

    settings = Settings(massive_api_key="test-massive-key", massive_cache_ttl_seconds=5)
    client = MassiveMarketDataClient(settings, transport=httpx.MockTransport(handler))
    # 10:30 EST regular session (60/390 = 0.1538 expected fraction -> expected vol ~6.15M -> RVOL ~3.25x)
    now_dt = datetime(2026, 12, 16, 15, 30, tzinfo=timezone.utc)
    snap = await client.fetch_ticker_snapshot("NVDA", redis=redis_client, now_utc=now_dt)
    assert snap is not None
    assert snap.provider == "massive"
    assert snap.is_synthetic is False
    assert snap.last_price == 148.5
    assert snap.rvol is not None and snap.rvol > 3.0
    assert snap.vol_5m_ratio is not None and snap.vol_5m_ratio == pytest.approx(4.0, rel=1e-2)
    assert snap.bid_ask_spread_pct is not None and snap.bid_ask_spread_pct < 0.05
    assert snap.avg_daily_dollar_volume_20d is not None and snap.avg_daily_dollar_volume_20d > 5_000_000_000
    assert calls["count"] == 3

    # Second lookup hits Redis cache (no additional HTTP calls)
    snap2 = await client.fetch_ticker_snapshot("NVDA", redis=redis_client, now_utc=now_dt)
    assert snap2 is not None and snap2.last_price == 148.5
    assert calls["count"] == 3


def test_synthetic_snapshot_always_labeled() -> None:
    snap = build_synthetic_snapshot("NVDA", {"last_price": 150.0, "bid_price": 149.98, "ask_price": 150.02})
    assert snap.is_synthetic is True
    assert snap.provider == "synthetic_fixture"
    assert snap.data_source_label == "[SYNTHETIC TEST DATA]"
    assert snap.bid_ask_spread_pct is not None
