from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utcnow


class Ticker(Base):
    __tablename__ = "tickers"

    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    company_name: Mapped[str] = mapped_column(String(255), nullable=False)
    exchange: Mapped[str] = mapped_column(String(32), nullable=False)
    sector: Mapped[str | None] = mapped_column(String(128), nullable=True)
    market_cap: Mapped[Decimal | None] = mapped_column(Numeric(20, 2), nullable=True)
    aliases: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    requires_qualifier: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class MarketSnapshot(Base):
    __tablename__ = "market_snapshots"
    __table_args__ = (
        CheckConstraint(
            "market_session IN ('pre_market', 'regular', 'after_hours', 'closed')",
            name="ck_market_snapshots_session",
        ),
        CheckConstraint(
            "data_freshness IN ('real_time', 'delayed', 'cached', 'synthetic', 'unavailable')",
            name="ck_market_snapshots_freshness",
        ),
        Index("idx_market_snapshots_symbol_time", "symbol", "captured_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    symbol: Mapped[str] = mapped_column(
        String(16), ForeignKey("tickers.symbol", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    market_session: Mapped[str] = mapped_column(String(24), nullable=False)
    last_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    prev_close: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    open_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    high_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    low_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    vwap: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    atr_14: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    bid_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    ask_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    bid_ask_spread_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    day_volume: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    avg_daily_volume_20d: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    avg_daily_dollar_volume_20d: Mapped[Decimal | None] = mapped_column(
        Numeric(20, 2), nullable=True
    )
    rvol: Mapped[float | None] = mapped_column(Float, nullable=True)
    vol_5m_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_move_5m_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_move_30m_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    day_change_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    pre_news_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    post_news_price_change_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    pre_news_volume_5m: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    post_news_volume_5m: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    post_news_volume_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    data_freshness: Mapped[str] = mapped_column(
        String(24), nullable=False, default="real_time"
    )
    delay_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    as_of_timestamp: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    served_from_cache: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    cache_age_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    data_source_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
