from __future__ import annotations

from datetime import datetime, timezone

import httpx
import redis.asyncio as aioredis

from app.core.config import Settings
from app.schemas.market import MarketSnapshotData
from app.services.market.base import BaseMarketDataProvider, classify_snapshot_freshness
from app.services.market.massive_client import determine_market_session


class FinnhubMarketProvider(BaseMarketDataProvider):
    """Optional quote provider using Finnhub /api/v1/quote (only when FINNHUB_API_KEY set)."""

    provider_id = "finnhub_quote"
    is_free = True
    is_optional = True

    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self.transport = transport

    @property
    def is_configured(self) -> bool:
        return self.settings.finnhub_configured

    async def fetch_ticker_snapshot(
        self,
        symbol: str,
        redis: aioredis.Redis | None = None,
        now_utc: datetime | None = None,
        reference_time: datetime | None = None,
    ) -> MarketSnapshotData | None:
        if not self.is_configured:
            return None
        sym = symbol.upper().strip()
        ref_now = now_utc or datetime.now(timezone.utc)
        url = f"{self.settings.finnhub_rest_url.rstrip('/')}/quote"

        async with httpx.AsyncClient(timeout=10.0, transport=self.transport) as client:
            resp = await client.get(
                url,
                params={"symbol": sym},
                headers={"X-Finnhub-Token": self.settings.clean_finnhub_api_key or ""},
            )
            resp.raise_for_status()
            q = resp.json()

        last_price = q.get("c")
        if not last_price or float(last_price) <= 0:
            return None
        ts_raw = q.get("t")
        as_of_ts = datetime.fromtimestamp(int(ts_raw), tz=timezone.utc) if ts_raw else None
        session, _ = determine_market_session(ref_now)
        freshness, delay_min = classify_snapshot_freshness(
            as_of_ts=as_of_ts,
            now_utc=ref_now,
            market_session=session,
            exchange_delay_minutes=0,
            is_cached=False,
        )
        return MarketSnapshotData(
            symbol=sym,
            provider=self.provider_id,
            captured_at=ref_now,
            market_session=session,
            last_price=float(last_price),
            prev_close=float(q["pc"]) if q.get("pc") else None,
            open_price=float(q["o"]) if q.get("o") else None,
            high_price=float(q["h"]) if q.get("h") else None,
            low_price=float(q["l"]) if q.get("l") else None,
            day_change_pct=float(q["dp"]) if q.get("dp") is not None else None,
            data_freshness=freshness,
            delay_minutes=delay_min,
            as_of_timestamp=as_of_ts,
            served_from_cache=False,
            cache_age_seconds=0,
            is_synthetic=False,
        )
