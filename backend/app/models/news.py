from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, utcnow


class StoryCluster(Base):
    __tablename__ = "story_clusters"
    __table_args__ = (Index("idx_story_clusters_last_seen", "last_seen_at"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    canonical_headline: Mapped[str] = mapped_column(Text, nullable=False)
    simhash: Mapped[int] = mapped_column(BigInteger, nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    article_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class NewsArticle(Base):
    __tablename__ = "news_articles"
    __table_args__ = (
        CheckConstraint(
            "provider IN ('benzinga', 'finnhub', 'synthetic_fixture')",
            name="ck_news_articles_provider",
        ),
        UniqueConstraint("provider", "external_id", name="uq_news_provider_external"),
        Index("idx_news_published", "published_at"),
        Index("idx_news_url_hash", "url_hash"),
        Index("idx_news_synthetic", "is_synthetic", "published_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    url_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    headline: Mapped[str] = mapped_column(Text, nullable=False)
    teaser: Mapped[str | None] = mapped_column(Text, nullable=True)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    author: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_name: Mapped[str] = mapped_column(String(128), nullable=False)
    source_credibility_tier: Mapped[int] = mapped_column(Integer, nullable=False)
    source_credibility_score: Mapped[float] = mapped_column(Float, nullable=False)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    story_cluster_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("story_clusters.id", ondelete="SET NULL"),
        nullable=True,
    )
    novelty_score: Mapped[float] = mapped_column(Float, nullable=False)
    is_recap: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    data_source_label: Mapped[str | None] = mapped_column(String(64), nullable=True)

    ticker_links: Mapped[list[ArticleTicker]] = relationship(
        "ArticleTicker", back_populates="article", cascade="all, delete-orphan"
    )
    story_cluster: Mapped[StoryCluster | None] = relationship("StoryCluster")


class ArticleTicker(Base):
    __tablename__ = "article_tickers"
    __table_args__ = (
        CheckConstraint("role IN ('primary', 'mentioned')", name="ck_article_tickers_role"),
    )

    article_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("news_articles.id", ondelete="CASCADE"),
        primary_key=True,
    )
    symbol: Mapped[str] = mapped_column(
        String(16), ForeignKey("tickers.symbol", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    extraction_method: Mapped[str] = mapped_column(String(64), nullable=False)

    article: Mapped[NewsArticle] = relationship("NewsArticle", back_populates="ticker_links")


class IngestionCursor(Base):
    __tablename__ = "ingestion_cursors"

    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    last_cursor: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_polled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    circuit_state: Mapped[str] = mapped_column(String(16), nullable=False, default="CLOSED")
