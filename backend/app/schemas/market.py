from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel

MarketSession = Literal["pre_market", "regular", "after_hours", "closed"]
DataFreshness = Literal["real_time", "delayed", "cached", "synthetic", "unavailable"]


class MarketSnapshotData(BaseModel):
    symbol: str
    provider: str
    captured_at: datetime
    market_session: MarketSession
    last_price: Optional[float] = None
    prev_close: Optional[float] = None
    open_price: Optional[float] = None
    high_price: Optional[float] = None
    low_price: Optional[float] = None
    vwap: Optional[float] = None
    atr_14: Optional[float] = None
    bid_price: Optional[float] = None
    ask_price: Optional[float] = None
    bid_ask_spread_pct: Optional[float] = None
    day_volume: Optional[int] = None
    avg_daily_volume_20d: Optional[int] = None
    avg_daily_dollar_volume_20d: Optional[float] = None
    rvol: Optional[float] = None
    vol_5m_ratio: Optional[float] = None
    price_move_5m_pct: Optional[float] = None
    price_move_30m_pct: Optional[float] = None
    day_change_pct: Optional[float] = None
    pre_news_price: Optional[float] = None
    post_news_price_change_pct: Optional[float] = None
    pre_news_volume_5m: Optional[int] = None
    post_news_volume_5m: Optional[int] = None
    post_news_volume_ratio: Optional[float] = None
    data_freshness: DataFreshness = "real_time"
    delay_minutes: int = 0
    as_of_timestamp: Optional[datetime] = None
    served_from_cache: bool = False
    cache_age_seconds: int = 0
    is_synthetic: bool = False
    data_source_label: Optional[str] = None


class TickerOut(BaseModel):
    symbol: str
    company_name: str
    exchange: str
    sector: Optional[str] = None
    market_cap: Optional[float] = None
    requires_qualifier: bool
    is_active: bool
    signal_count: int = 0
