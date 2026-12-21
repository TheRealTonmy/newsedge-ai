from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, utcnow
from app.models.market import MarketSnapshot
from app.models.news import NewsArticle


class CatalystAnalysis(Base):
    __tablename__ = "catalyst_analyses"
    __table_args__ = (
        CheckConstraint(
            "direction IN ('BULLISH', 'BEARISH', 'NEUTRAL', 'MIXED')",
            name="ck_catalyst_direction",
        ),
        UniqueConstraint("article_id", "symbol", name="uq_catalyst_article_symbol"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    article_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("news_articles.id", ondelete="CASCADE"),
        nullable=False,
    )
    symbol: Mapped[str] = mapped_column(
        String(16), ForeignKey("tickers.symbol", ondelete="CASCADE"), nullable=False
    )
    model_name: Mapped[str] = mapped_column(String(64), nullable=False)
    catalyst_type: Mapped[str] = mapped_column(String(48), nullable=False)
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    materiality_score: Mapped[float] = mapped_column(Float, nullable=False)
    priced_in_assessment: Mapped[str] = mapped_column(String(32), nullable=False)
    has_dilution_risk: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    has_regulatory_risk: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    has_going_concern_risk: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    key_facts: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    risk_factors: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    bullish_arguments: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    bearish_arguments: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    invalidation_conditions: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    reasoning_summary: Mapped[str] = mapped_column(Text, nullable=False)
    llm_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    sentiment_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    is_breaking_news: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    urgency_tier: Mapped[str] = mapped_column(
        String(24), nullable=False, default="STANDARD"
    )
    stock_impact_score: Mapped[float] = mapped_column(Float, nullable=False, default=50.0)
    is_official_announcement: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    is_market_moving: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    served_from_cache: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class TradingSignal(Base):
    __tablename__ = "trading_signals"
    __table_args__ = (
        CheckConstraint(
            "signal_type IN ('BUY', 'WATCH', 'AVOID', 'BEARISH')",
            name="ck_trading_signals_type",
        ),
        CheckConstraint(
            "confidence_tier IN ('HIGH', 'MEDIUM', 'LOW')",
            name="ck_trading_signals_confidence_tier",
        ),
        CheckConstraint(
            "risk_level IN ('LOW', 'MODERATE', 'HIGH', 'EXTREME')",
            name="ck_trading_signals_risk_level",
        ),
        CheckConstraint(
            "time_horizon IN ('INTRADAY', 'SWING_1_5D', 'MULTI_WEEK', 'EVENT_DRIVEN')",
            name="ck_trading_signals_time_horizon",
        ),
        UniqueConstraint("article_id", "symbol", name="uq_signal_article_symbol"),
        Index("idx_signals_created", "created_at"),
        Index("idx_signals_type_synthetic", "signal_type", "is_synthetic", "created_at"),
        Index("idx_signals_symbol_created", "symbol", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    article_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("news_articles.id", ondelete="CASCADE"),
        nullable=False,
    )
    catalyst_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("catalyst_analyses.id", ondelete="CASCADE"),
        nullable=False,
    )
    market_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("market_snapshots.id", ondelete="SET NULL"),
        nullable=True,
    )
    symbol: Mapped[str] = mapped_column(
        String(16), ForeignKey("tickers.symbol", ondelete="CASCADE"), nullable=False
    )
    signal_type: Mapped[str] = mapped_column(String(16), nullable=False)
    composite_score: Mapped[float] = mapped_column(Float, nullable=False)
    confidence_tier: Mapped[str] = mapped_column(String(16), nullable=False)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False, default="MODERATE")
    time_horizon: Mapped[str] = mapped_column(
        String(24), nullable=False, default="SWING_1_5D"
    )
    credibility_score: Mapped[float] = mapped_column(Float, nullable=False)
    novelty_score: Mapped[float] = mapped_column(Float, nullable=False)
    reaction_score: Mapped[float] = mapped_column(Float, nullable=False)
    volume_score: Mapped[float] = mapped_column(Float, nullable=False)
    liquidity_score: Mapped[float] = mapped_column(Float, nullable=False)
    risk_safety_score: Mapped[float] = mapped_column(Float, nullable=False)
    gate_passed_all: Mapped[bool] = mapped_column(Boolean, nullable=False)
    gate_audit: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    primary_reason: Mapped[str] = mapped_column(Text, nullable=False)
    advisory_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    data_source_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    article: Mapped[NewsArticle] = relationship("NewsArticle")
    catalyst: Mapped[CatalystAnalysis] = relationship("CatalystAnalysis")
    market_snapshot: Mapped[MarketSnapshot | None] = relationship("MarketSnapshot")
