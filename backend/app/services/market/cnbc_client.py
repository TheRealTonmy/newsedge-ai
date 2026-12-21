from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import httpx
import redis.asyncio as aioredis

from app.core.config import Settings
from app.schemas.market import MarketSession, MarketSnapshotData
from app.services.market.base import BaseMarketDataProvider, classify_snapshot_freshness
from app.services.market.massive_client import determine_market_session

logger = logging.getLogger(__name__)
_CNBC_URL = "https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol"


def _parse_num(raw: Any) -> float | None:
    if raw is None:
        return None
    text = str(raw).strip().replace(",", "").replace("%", "").replace("+", "")
    if not text or text == "-":
        return None
    mult = 1.0
    if text[-1:].upper() == "K":
        mult = 1_000.0
        text = text[:-1]
    elif text[-1:].upper() == "M":
        mult = 1_000_000.0
        text = text[:-1]
    elif text[-1:].upper() == "B":
        mult = 1_000_000_000.0
        text = text[:-1]
    elif text[-1:].upper() == "T":
        mult = 1_000_000_000_000.0
        text = text[:-1]
    try:
        return float(text) * mult
    except ValueError:
        return None


def _parse_cnbc_ts(raw: str | None) -> datetime | None:
    if not raw:
        return None
    text = raw.strip()
    try:
        dt = datetime.fromisoformat(text)
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


class CnbcQuoteMarketProvider(BaseMarketDataProvider):
    """Free secondary market-data fallback using CNBC public JSON quote service."""

    provider_id = "cnbc_quote"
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
            resp = await client.get(
                _CNBC_URL,
                params={
                    "symbols": sym,
                    "requestMethod": "itv",
                    "noform": "1",
                    "partnerId": "2",
                    "fund": "1",
                    "exthrs": "1",
                    "output": "json",
                },
                headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
            )
            resp.raise_for_status()
            payload = resp.json()

        quotes = (payload.get("FormattedQuoteResult") or {}).get("FormattedQuote") or []
        if not quotes:
            return None
        q = quotes[0]
        ext = q.get("ExtendedMktQuote") or {}

        use_ext = bool(ext.get("last")) and q.get("curmktstatus") in ("PRE_MKT", "POST_MKT")
        last_price = _parse_num(ext.get("last") if use_ext else q.get("last"))
        prev_close = _parse_num(q.get("previous_day_closing"))
        day_change_pct = _parse_num(ext.get("change_pct") if use_ext else q.get("change_pct"))
        day_volume = int(_parse_num(q.get("volume")) or 0) or None
        avg_vol = int(_parse_num(q.get("tendayavgvol")) or 0) or None
        avg_dollar = round(avg_vol * (last_price or prev_close or 0.0), 2) if avg_vol and (last_price or prev_close) else None

        mkt_status = str(q.get("curmktstatus") or "").upper()
        session: MarketSession
        if mkt_status == "PRE_MKT":
            session = "pre_market"
        elif mkt_status == "POST_MKT":
            session = "after_hours"
        elif mkt_status == "REG_MKT":
            session = "regular"
        else:
            session, _ = determine_market_session(ref_now)

        as_of_ts = _parse_cnbc_ts(ext.get("last_time") if use_ext else q.get("last_time"))
        is_rt_flag = str(q.get("realTime", "")).lower() == "true"
        rvol = round(day_volume / avg_vol, 3) if (day_volume and avg_vol and avg_vol > 0) else None

        freshness, delay_min = classify_snapshot_freshness(
            as_of_ts=as_of_ts,
            now_utc=ref_now,
            market_session=session,
            exchange_delay_minutes=0 if is_rt_flag else 15,
            is_cached=False,
        )

        return MarketSnapshotData(
            symbol=sym,
            provider=self.provider_id,
            captured_at=ref_now,
            market_session=session,
            last_price=last_price,
            prev_close=prev_close,
            open_price=_parse_num(q.get("open")) or None,
            high_price=_parse_num(q.get("high")) or None,
            low_price=_parse_num(q.get("low")) or None,
            vwap=None,
            atr_14=None,
            bid_price=None,
            ask_price=None,
            bid_ask_spread_pct=None,
            day_volume=day_volume,
            avg_daily_volume_20d=avg_vol,
            avg_daily_dollar_volume_20d=avg_dollar,
            rvol=rvol,
            day_change_pct=day_change_pct,
            data_freshness=freshness,
            delay_minutes=delay_min,
            as_of_timestamp=as_of_ts,
            served_from_cache=False,
            cache_age_seconds=0,
            is_synthetic=False,
        )
