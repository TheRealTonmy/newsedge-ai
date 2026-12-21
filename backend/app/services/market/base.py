from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone

import redis.asyncio as aioredis

from app.schemas.market import DataFreshness, MarketSession, MarketSnapshotData


def classify_snapshot_freshness(
    *,
    as_of_ts: datetime | None,
    now_utc: datetime,
    market_session: MarketSession,
    exchange_delay_minutes: int | None = None,
    is_cached: bool = False,
    is_synthetic: bool = False,
) -> tuple[DataFreshness, int]:
    """Classify snapshot freshness strictly — NEVER pretend delayed/cached data is real-time."""
    if is_synthetic:
        return "synthetic", 0
    if is_cached:
        delay = max(0, exchange_delay_minutes or 0)
        return "cached", delay
    if exchange_delay_minutes is not None and exchange_delay_minutes > 0:
        return "delayed", int(exchange_delay_minutes)
    if as_of_ts is not None and market_session in ("pre_market", "regular", "after_hours"):
        ref = as_of_ts if as_of_ts.tzinfo else as_of_ts.replace(tzinfo=timezone.utc)
        lag_seconds = max(0.0, (now_utc - ref).total_seconds())
        if lag_seconds > 120.0:
            return "delayed", max(1, round(lag_seconds / 60.0))
    return "real_time", 0


class BaseMarketDataProvider(ABC):
    """Provider-independent interface for US equity market snapshot providers."""

    provider_id: str
    is_free: bool
    is_optional: bool

    @property
    @abstractmethod
    def is_configured(self) -> bool: ...

    @abstractmethod
    async def fetch_ticker_snapshot(
        self,
        symbol: str,
        redis: aioredis.Redis | None = None,
        now_utc: datetime | None = None,
    ) -> MarketSnapshotData | None: ...
