from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import httpx
import redis.asyncio as aioredis

from app.core.config import Settings
from app.schemas.market import MarketSnapshotData
from app.services.market.base import (
    BaseMarketDataProvider,
    classify_snapshot_freshness,
    compute_pre_post_news_reaction,
)
from app.services.market.massive_client import (
    compute_atr_14,
    compute_pct_change,
    determine_market_session,
)

logger = logging.getLogger(__name__)
_HOSTS = ("https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com")
_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"


class YahooFinanceMarketProvider(BaseMarketDataProvider):
    """Free US equity market data adapter (Yahoo Finance Chart v8 — zero API key).

    Provides OHLCV, intraday 1m VWAP, 5m/30m reactions, 20d ADV, ATR-14, and RVOL.
    Leaves bid_ask_spread_pct as None honestly (no Level-1 NBBO quotes on free feed).
    """

    provider_id = "yahoo_finance"
    is_free = True
    is_optional = False

    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self.transport = transport

    @property
    def is_configured(self) -> bool:
        return self.settings.enable_free_market_sources

    async def _fetch_chart(
        self, client: httpx.AsyncClient, symbol: str, params: dict[str, str]
    ) -> dict[str, Any]:
        last_exc: Exception | None = None
        for host in _HOSTS:
            try:
                resp = await client.get(
                    f"{host}/v8/finance/chart/{symbol}",
                    params=params,
                    headers={"User-Agent": _UA, "Accept": "application/json"},
                )
                resp.raise_for_status()
                return resp.json()
            except Exception as exc:
                last_exc = exc
        raise last_exc or RuntimeError(f"Yahoo Finance chart failed for {symbol}")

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

        async with httpx.AsyncClient(timeout=10.0, transport=self.transport) as client:
            daily_json = await self._fetch_chart(
                client, sym, {"range": "1mo", "interval": "1d"}
            )
            intra_json = await self._fetch_chart(
                client,
                sym,
                {"range": "1d", "interval": "1m", "includePrePost": "true"},
            )

        daily_res = ((daily_json.get("chart") or {}).get("result") or [{}])[0]
        intra_res = ((intra_json.get("chart") or {}).get("result") or [{}])[0]
        meta = intra_res.get("meta") or daily_res.get("meta") or {}

        last_price = _to_float(meta.get("regularMarketPrice"))
        prev_close = _to_float(meta.get("chartPreviousClose") or meta.get("previousClose"))
        high_price = _to_float(meta.get("regularMarketDayHigh"))
        low_price = _to_float(meta.get("regularMarketDayLow"))
        day_volume = _to_int(meta.get("regularMarketVolume"))
        exchange_delay = _to_int(meta.get("exchangeDataDelayedBy"))
        reg_ts_raw = _to_int(meta.get("regularMarketTime"))

        # Daily 20-bar ADV, Dollar Volume, ATR-14
        daily_quote = ((daily_res.get("indicators") or {}).get("quote") or [{}])[0]
        d_highs = daily_quote.get("high") or []
        d_lows = daily_quote.get("low") or []
        d_closes = daily_quote.get("close") or []
        d_vols = daily_quote.get("volume") or []
        daily_bars: list[dict[str, float]] = []
        for h, l, c, v in zip(d_highs, d_lows, d_closes, d_vols):
            if h is None or l is None or c is None or v is None:
                continue
            daily_bars.append({"h": float(h), "l": float(l), "c": float(c), "v": float(v)})

        recent_20 = daily_bars[-20:]
        avg_daily_vol_20d: int | None = None
        avg_daily_dollar_vol_20d: float | None = None
        if recent_20:
            avg_daily_vol_20d = int(sum(b["v"] for b in recent_20) / len(recent_20))
            avg_daily_dollar_vol_20d = round(
                sum(b["v"] * b["c"] for b in recent_20) / len(recent_20), 2
            )
        atr_14 = compute_atr_14(daily_bars)

        # Intraday 1m bars -> VWAP, 5m/30m move, 5m volume surge
        intra_ts = intra_res.get("timestamp") or []
        intra_quote = ((intra_res.get("indicators") or {}).get("quote") or [{}])[0]
        i_closes = intra_quote.get("close") or []
        i_highs = intra_quote.get("high") or []
        i_lows = intra_quote.get("low") or []
        i_vols = intra_quote.get("volume") or []

        valid_bars: list[dict[str, float]] = []
        for ts, h, l, c, v in zip(intra_ts, i_highs, i_lows, i_closes, i_vols):
            if c is None:
                continue
            valid_bars.append(
                {
                    "ts": float(ts),
                    "h": float(h if h is not None else c),
                    "l": float(l if l is not None else c),
                    "c": float(c),
                    "v": float(v or 0.0),
                }
            )

        open_price = valid_bars[0]["c"] if valid_bars else None
        vwap: float | None = None
        price_move_5m_pct: float | None = None
        price_move_30m_pct: float | None = None
        vol_5m_ratio: float | None = None
        as_of_ts: datetime | None = (
            datetime.fromtimestamp(reg_ts_raw, tz=timezone.utc) if reg_ts_raw else None
        )

        if valid_bars:
            if last_price is None:
                last_price = valid_bars[-1]["c"]
            bar_ts = datetime.fromtimestamp(valid_bars[-1]["ts"], tz=timezone.utc)
            if as_of_ts is None or bar_ts > as_of_ts:
                as_of_ts = bar_ts

            total_vol = sum(b["v"] for b in valid_bars)
            if total_vol > 0:
                pv = sum(((b["h"] + b["l"] + b["c"]) / 3.0) * b["v"] for b in valid_bars)
                vwap = round(pv / total_vol, 4)

            if len(valid_bars) >= 5:
                price_move_5m_pct = compute_pct_change(last_price, valid_bars[-5]["c"])
                recent_5m_vol = sum(b["v"] for b in valid_bars[-5:])
                prior = valid_bars[:-5]
                if prior:
                    avg_5m = (sum(b["v"] for b in prior) / len(prior)) * 5.0
                    if avg_5m > 0:
                        vol_5m_ratio = round(recent_5m_vol / avg_5m, 3)

            ref_30_idx = max(0, len(valid_bars) - 30)
            price_move_30m_pct = compute_pct_change(last_price, valid_bars[ref_30_idx]["c"])

        pre_px, post_chg, pre_v5, post_v5, post_vr = compute_pre_post_news_reaction(
            valid_bars, reference_time, last_price
        )

        market_session, elapsed_min = determine_market_session(ref_now)
        rvol: float | None = None
        if day_volume is not None and avg_daily_vol_20d and avg_daily_vol_20d > 0:
            if market_session == "regular":
                expected_frac = max(0.05, min(1.0, elapsed_min / 390.0))
                rvol = round(day_volume / (avg_daily_vol_20d * expected_frac), 3)
            else:
                rvol = round(day_volume / avg_daily_vol_20d, 3)

        day_change_pct = _to_float(meta.get("regularMarketChangePercent"))
        if day_change_pct is None:
            day_change_pct = compute_pct_change(last_price, prev_close)

        freshness, delay_min = classify_snapshot_freshness(
            as_of_ts=as_of_ts,
            now_utc=ref_now,
            market_session=market_session,
            exchange_delay_minutes=exchange_delay,
            is_cached=False,
        )

        return MarketSnapshotData(
            symbol=sym,
            provider=self.provider_id,
            captured_at=ref_now,
            market_session=market_session,
            last_price=last_price,
            prev_close=prev_close,
            open_price=open_price,
            high_price=high_price,
            low_price=low_price,
            vwap=vwap,
            atr_14=atr_14,
            bid_price=None,
            ask_price=None,
            bid_ask_spread_pct=None,  # Free OHLCV feed does not provide L1 NBBO quotes
            day_volume=day_volume,
            avg_daily_volume_20d=avg_daily_vol_20d,
            avg_daily_dollar_volume_20d=avg_daily_dollar_vol_20d,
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
            data_freshness=freshness,
            delay_minutes=delay_min,
            as_of_timestamp=as_of_ts,
            served_from_cache=False,
            cache_age_seconds=0,
            is_synthetic=False,
        )


def _to_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _to_int(val: Any) -> int | None:
    if val is None:
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None
