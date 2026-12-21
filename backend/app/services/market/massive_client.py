from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import redis.asyncio as aioredis

from app.core.config import Settings
from app.schemas.market import MarketSession, MarketSnapshotData
from app.schemas.news import SYNTHETIC_DATA_LABEL
from app.services.market.base import compute_pre_post_news_reaction

logger = logging.getLogger(__name__)
_ET = ZoneInfo("America/New_York")


def determine_market_session(now_utc: datetime | None = None) -> tuple[MarketSession, float]:
    """Return (market_session, elapsed_regular_minutes)."""
    ref = (now_utc or datetime.now(timezone.utc)).astimezone(_ET)
    if ref.weekday() >= 5:  # Saturday / Sunday
        return "closed", 0.0
    minute_of_day = ref.hour * 60 + ref.minute + (ref.second / 60.0)
    if 240 <= minute_of_day < 570:  # 04:00 - 09:30 ET
        return "pre_market", 0.0
    if 570 <= minute_of_day < 960:  # 09:30 - 16:00 ET
        return "regular", max(1.0, minute_of_day - 570.0)
    if 960 <= minute_of_day < 1200:  # 16:00 - 20:00 ET
        return "after_hours", 390.0
    return "closed", 0.0


def compute_spread_pct(bid: float | None, ask: float | None) -> float | None:
    if bid is None or ask is None or bid <= 0 or ask <= 0 or ask < bid:
        return None
    mid = (bid + ask) / 2.0
    if mid <= 0:
        return None
    return round(((ask - bid) / mid) * 100.0, 4)


def compute_atr_14(daily_bars: list[dict[str, Any]]) -> float | None:
    """Compute 14-period Average True Range from chronological daily OHLC bars."""
    if len(daily_bars) < 2:
        return None
    true_ranges: list[float] = []
    for i in range(1, len(daily_bars)):
        high = float(daily_bars[i].get("h", 0.0))
        low = float(daily_bars[i].get("l", 0.0))
        prev_close = float(daily_bars[i - 1].get("c", 0.0))
        tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        if tr >= 0:
            true_ranges.append(tr)
    if not true_ranges:
        return None
    window = true_ranges[-14:]
    return round(sum(window) / len(window), 4)


def compute_pct_change(current: float | None, reference: float | None) -> float | None:
    if current is None or reference is None or reference <= 0:
        return None
    return round(((current - reference) / reference) * 100.0, 4)


def build_synthetic_snapshot(symbol: str, data: dict[str, Any]) -> MarketSnapshotData:
    """Wrap an explicitly labeled synthetic test fixture snapshot."""
    return MarketSnapshotData(
        symbol=symbol.upper(),
        provider="synthetic_fixture",
        captured_at=datetime.now(timezone.utc),
        market_session=data.get("market_session", "regular"),
        last_price=data.get("last_price"),
        prev_close=data.get("prev_close"),
        open_price=data.get("open_price"),
        high_price=data.get("high_price"),
        low_price=data.get("low_price"),
        vwap=data.get("vwap"),
        atr_14=data.get("atr_14"),
        bid_price=data.get("bid_price"),
        ask_price=data.get("ask_price"),
        bid_ask_spread_pct=data.get("bid_ask_spread_pct")
        or compute_spread_pct(data.get("bid_price"), data.get("ask_price")),
        day_volume=data.get("day_volume"),
        avg_daily_volume_20d=data.get("avg_daily_volume_20d"),
        avg_daily_dollar_volume_20d=data.get("avg_daily_dollar_volume_20d"),
        rvol=data.get("rvol"),
        vol_5m_ratio=data.get("vol_5m_ratio"),
        price_move_5m_pct=data.get("price_move_5m_pct"),
        price_move_30m_pct=data.get("price_move_30m_pct"),
        day_change_pct=data.get("day_change_pct"),
        pre_news_price=data.get("pre_news_price"),
        post_news_price_change_pct=data.get("post_news_price_change_pct"),
        pre_news_volume_5m=data.get("pre_news_volume_5m"),
        post_news_volume_5m=data.get("post_news_volume_5m"),
        post_news_volume_ratio=data.get("post_news_volume_ratio"),
        data_freshness="synthetic",
        delay_minutes=0,
        as_of_timestamp=datetime.now(timezone.utc),
        served_from_cache=False,
        cache_age_seconds=0,
        is_synthetic=True,
        data_source_label=SYNTHETIC_DATA_LABEL,
    )


class MassiveMarketDataClient:
    """Massive (formerly Polygon.io) REST market data adapter.

    RULE 3 ENFORCEMENT:
    When MASSIVE_API_KEY is missing, fetch_ticker_snapshot ALWAYS returns None.
    It never invents or randomizes stock prices, spreads, or volumes.
    """

    provider_id = "massive"
    is_free = False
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
        return self.settings.massive_configured

    async def fetch_ticker_snapshot(
        self,
        symbol: str,
        redis: aioredis.Redis | None = None,
        now_utc: datetime | None = None,
        reference_time: datetime | None = None,
    ) -> MarketSnapshotData | None:
        sym = symbol.upper().strip()
        if not self.is_configured:
            logger.debug("Massive unconfigured (missing MASSIVE_API_KEY); returning None for %s", sym)
            return None

        cache_key = f"cache:massive:snapshot:{sym}"
        if redis is not None:
            cached = await redis.get(cache_key)
            if cached:
                try:
                    return MarketSnapshotData.model_validate_json(cached)
                except Exception:
                    pass

        ref_now = now_utc or datetime.now(timezone.utc)
        base = self.settings.massive_base_url.rstrip("/")
        headers = {
            "Authorization": f"Bearer {self.settings.massive_api_key}",
            "Accept": "application/json",
        }
        from_daily = (ref_now.date() - timedelta(days=35)).isoformat()
        to_daily = ref_now.date().isoformat()
        from_min_ms = int((ref_now - timedelta(minutes=35)).timestamp() * 1000)
        to_min_ms = int(ref_now.timestamp() * 1000)

        async with httpx.AsyncClient(timeout=12.0, transport=self.transport) as client:
            snap_resp = await client.get(
                f"{base}/v2/snapshot/locale/us/markets/stocks/tickers/{sym}",
                headers=headers,
            )
            snap_resp.raise_for_status()
            snap_json = snap_resp.json()

            daily_resp = await client.get(
                f"{base}/v2/aggs/ticker/{sym}/range/1/day/{from_daily}/{to_daily}",
                params={"adjusted": "true", "sort": "asc", "limit": 30},
                headers=headers,
            )
            daily_resp.raise_for_status()
            daily_bars = daily_resp.json().get("results") or []

            min_resp = await client.get(
                f"{base}/v2/aggs/ticker/{sym}/range/1/minute/{from_min_ms}/{to_min_ms}",
                params={"adjusted": "true", "sort": "asc", "limit": 45},
                headers=headers,
            )
            min_resp.raise_for_status()
            min_bars = min_resp.json().get("results") or []

        ticker_obj = snap_json.get("ticker") or {}
        day = ticker_obj.get("day") or {}
        prev_day = ticker_obj.get("prevDay") or {}
        last_trade = ticker_obj.get("lastTrade") or {}
        last_quote = ticker_obj.get("lastQuote") or {}
        last_min = ticker_obj.get("min") or {}

        last_price = _to_float(last_trade.get("p") or last_min.get("c") or day.get("c"))
        prev_close = _to_float(prev_day.get("c"))
        open_price = _to_float(day.get("o"))
        high_price = _to_float(day.get("h"))
        low_price = _to_float(day.get("l"))
        vwap = _to_float(day.get("vw") or last_min.get("vw"))
        day_volume = _to_int(day.get("v"))
        bid_price = _to_float(last_quote.get("p"))
        ask_price = _to_float(last_quote.get("P"))
        spread_pct = compute_spread_pct(bid_price, ask_price)

        # Compute 20-day liquidity & ATR-14 from daily bars
        recent_20 = daily_bars[-20:] if len(daily_bars) > 0 else []
        avg_daily_volume_20d: int | None = None
        avg_daily_dollar_volume_20d: float | None = None
        if recent_20:
            vols = [float(b.get("v", 0.0)) for b in recent_20]
            dollar_vols = [
                float(b.get("v", 0.0)) * float(b.get("vw") or b.get("c") or 0.0)
                for b in recent_20
            ]
            avg_daily_volume_20d = int(sum(vols) / len(vols))
            avg_daily_dollar_volume_20d = round(sum(dollar_vols) / len(dollar_vols), 2)

        atr_14 = compute_atr_14(daily_bars)

        # Session and time-of-day normalized RVOL
        market_session, elapsed_regular_min = determine_market_session(ref_now)
        rvol: float | None = None
        if day_volume is not None and avg_daily_volume_20d and avg_daily_volume_20d > 0:
            if market_session == "regular":
                expected_frac = max(0.05, min(1.0, elapsed_regular_min / 390.0))
                rvol = round(day_volume / (avg_daily_volume_20d * expected_frac), 3)
            else:
                rvol = round(day_volume / avg_daily_volume_20d, 3)

        # 5-minute & 30-minute intraday price reactions and 5m volume ratio
        price_move_5m_pct: float | None = None
        price_move_30m_pct: float | None = None
        vol_5m_ratio: float | None = None
        if min_bars and last_price is not None:
            if len(min_bars) >= 5:
                ref_5m = _to_float(min_bars[-5].get("c"))
                price_move_5m_pct = compute_pct_change(last_price, ref_5m)
                recent_5m_vol = sum(float(b.get("v", 0.0)) for b in min_bars[-5:])
                prior_bars = min_bars[:-5]
                if prior_bars:
                    prior_avg_5m = (
                        sum(float(b.get("v", 0.0)) for b in prior_bars) / len(prior_bars)
                    ) * 5.0
                    if prior_avg_5m > 0:
                        vol_5m_ratio = round(recent_5m_vol / prior_avg_5m, 3)
            ref_30m = _to_float(min_bars[0].get("c"))
            price_move_30m_pct = compute_pct_change(last_price, ref_30m)

        day_change_pct = _to_float(ticker_obj.get("todaysChangePerc"))
        if day_change_pct is None:
            day_change_pct = compute_pct_change(last_price, prev_close)

        norm_min_bars = [
            {
                "ts": float(b.get("t", 0.0)) / 1000.0,
                "c": float(b.get("c", 0.0)),
                "v": float(b.get("v", 0.0)),
            }
            for b in min_bars
            if b.get("t") is not None and b.get("c") is not None
        ]
        pre_px, post_chg, pre_v5, post_v5, post_vr = compute_pre_post_news_reaction(
            norm_min_bars, reference_time, last_price
        )

        snapshot = MarketSnapshotData(
            symbol=sym,
            provider="massive",
            captured_at=ref_now,
            market_session=market_session,
            last_price=last_price,
            prev_close=prev_close,
            open_price=open_price,
            high_price=high_price,
            low_price=low_price,
            vwap=vwap,
            atr_14=atr_14,
            bid_price=bid_price,
            ask_price=ask_price,
            bid_ask_spread_pct=spread_pct,
            day_volume=day_volume,
            avg_daily_volume_20d=avg_daily_volume_20d,
            avg_daily_dollar_volume_20d=avg_daily_dollar_volume_20d,
            rvol=rvol,
            vol_5m_ratio=vol_5m_ratio,
            price_move_5m_pct=price_move_5m_pct,
            price_move_30m_pct=price_move_30m_pct,
            day_change_pct=day_change_pct,
            pre_news_price=pre_px,
            post_news_price_change_pct=post_chg,
            pre_news_volume_5m=pre_v5,
            post_news_volume_5m=post_v5,
            post_news_volume_ratio=post_vr,
            is_synthetic=False,
            data_source_label=None,
        )

        if redis is not None:
            await redis.set(
                cache_key,
                json.dumps(snapshot.model_dump(mode="json")),
                ex=self.settings.massive_cache_ttl_seconds,
            )
        return snapshot


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
