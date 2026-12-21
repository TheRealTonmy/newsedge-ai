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


def compute_pre_post_news_reaction(
    bars: list[dict[str, float]],
    reference_time: datetime | None,
    last_price: float | None,
) -> tuple[float | None, float | None, int | None, int | None, float | None]:
    """Compare market price & 5m volume immediately BEFORE vs. AFTER a news event timestamp.

    Each bar must contain numeric keys: 'ts' (unix seconds), 'c' (close), 'v' (volume).
    Returns (pre_news_price, post_news_price_change_pct, pre_vol_5m, post_vol_5m, vol_ratio).
    Returns all None honestly when intraday bars do not bracket reference_time.
    """
    if reference_time is None or not bars:
        return None, None, None, None, None
    ref_utc = (
        reference_time.astimezone(timezone.utc)
        if reference_time.tzinfo
        else reference_time.replace(tzinfo=timezone.utc)
    )
    ref_ts = ref_utc.timestamp()

    # Only compute if the intraday bar series actually spans before the news timestamp
    first_ts = bars[0]["ts"]
    last_ts = bars[-1]["ts"]
    if ref_ts < first_ts or ref_ts > last_ts + 300.0:
        return None, None, None, None, None

    pre_bars = [b for b in bars if b["ts"] <= ref_ts]
    post_bars = [b for b in bars if b["ts"] > ref_ts]
    if not pre_bars:
        return None, None, None, None, None

    pre_price = round(float(pre_bars[-1]["c"]), 4)
    compare_price = last_price if (last_price is not None and last_price > 0) else (
        float(post_bars[-1]["c"]) if post_bars else None
    )
    post_chg_pct: float | None = None
    if compare_price is not None and pre_price > 0:
        post_chg_pct = round(((compare_price - pre_price) / pre_price) * 100.0, 4)

    pre_window = pre_bars[-5:]
    post_window = post_bars[:5]
    pre_vol_5m = int(sum(b["v"] for b in pre_window)) if pre_window else None
    post_vol_5m = int(sum(b["v"] for b in post_window)) if post_window else None
    vol_ratio: float | None = None
    if pre_vol_5m and pre_vol_5m > 0 and post_vol_5m is not None:
        vol_ratio = round(post_vol_5m / pre_vol_5m, 3)

    return pre_price, post_chg_pct, pre_vol_5m, post_vol_5m, vol_ratio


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
        reference_time: datetime | None = None,
    ) -> MarketSnapshotData | None: ...
