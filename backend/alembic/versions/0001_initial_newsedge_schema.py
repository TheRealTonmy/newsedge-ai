"""Initial NEWSEDGE AI schema.

Revision ID: 0001_initial_newsedge_schema
Revises:
Create Date: 2026-12-21
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_initial_newsedge_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tickers",
        sa.Column("symbol", sa.String(length=16), primary_key=True),
        sa.Column("company_name", sa.String(length=255), nullable=False),
        sa.Column("exchange", sa.String(length=32), nullable=False),
        sa.Column("sector", sa.String(length=128), nullable=True),
        sa.Column("market_cap", sa.Numeric(precision=20, scale=2), nullable=True),
        sa.Column(
            "aliases",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "requires_qualifier",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    op.create_table(
        "story_clusters",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("canonical_headline", sa.Text(), nullable=False),
        sa.Column("simhash", sa.BigInteger(), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("article_count", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_index("idx_story_clusters_last_seen", "story_clusters", ["last_seen_at"])

    op.create_table(
        "ingestion_cursors",
        sa.Column("provider", sa.String(length=32), primary_key=True),
        sa.Column("last_cursor", sa.String(length=255), nullable=True),
        sa.Column("last_polled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "consecutive_failures", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "circuit_state",
            sa.String(length=16),
            nullable=False,
            server_default="CLOSED",
        ),
    )

    op.create_table(
        "news_articles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=False),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("url_hash", sa.String(length=64), nullable=True),
        sa.Column("headline", sa.Text(), nullable=False),
        sa.Column("teaser", sa.Text(), nullable=True),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("author", sa.String(length=255), nullable=True),
        sa.Column("source_name", sa.String(length=128), nullable=False),
        sa.Column("source_credibility_tier", sa.Integer(), nullable=False),
        sa.Column("source_credibility_score", sa.Float(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "ingested_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "story_cluster_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("story_clusters.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("novelty_score", sa.Float(), nullable=False),
        sa.Column(
            "is_recap", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "is_synthetic", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("data_source_label", sa.String(length=64), nullable=True),
        sa.CheckConstraint(
            "provider IN ('benzinga', 'finnhub', 'synthetic_fixture')",
            name="ck_news_articles_provider",
        ),
        sa.UniqueConstraint("provider", "external_id", name="uq_news_provider_external"),
    )
    op.create_index("idx_news_published", "news_articles", ["published_at"])
    op.create_index("idx_news_url_hash", "news_articles", ["url_hash"])
    op.create_index("idx_news_synthetic", "news_articles", ["is_synthetic", "published_at"])

    op.create_table(
        "article_tickers",
        sa.Column(
            "article_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("news_articles.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "symbol",
            sa.String(length=16),
            sa.ForeignKey("tickers.symbol", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("extraction_method", sa.String(length=64), nullable=False),
        sa.CheckConstraint("role IN ('primary', 'mentioned')", name="ck_article_tickers_role"),
    )

    op.create_table(
        "market_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "symbol",
            sa.String(length=16),
            sa.ForeignKey("tickers.symbol", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column(
            "captured_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("market_session", sa.String(length=24), nullable=False),
        sa.Column("last_price", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("prev_close", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("open_price", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("high_price", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("low_price", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("vwap", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("atr_14", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("bid_price", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("ask_price", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("bid_ask_spread_pct", sa.Float(), nullable=True),
        sa.Column("day_volume", sa.BigInteger(), nullable=True),
        sa.Column("avg_daily_volume_20d", sa.BigInteger(), nullable=True),
        sa.Column("avg_daily_dollar_volume_20d", sa.Numeric(precision=20, scale=2), nullable=True),
        sa.Column("rvol", sa.Float(), nullable=True),
        sa.Column("vol_5m_ratio", sa.Float(), nullable=True),
        sa.Column("price_move_5m_pct", sa.Float(), nullable=True),
        sa.Column("price_move_30m_pct", sa.Float(), nullable=True),
        sa.Column("day_change_pct", sa.Float(), nullable=True),
        sa.Column(
            "is_synthetic", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("data_source_label", sa.String(length=64), nullable=True),
        sa.CheckConstraint(
            "market_session IN ('pre_market', 'regular', 'after_hours', 'closed')",
            name="ck_market_snapshots_session",
        ),
    )
    op.create_index(
        "idx_market_snapshots_symbol_time", "market_snapshots", ["symbol", "captured_at"]
    )

    op.create_table(
        "catalyst_analyses",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "article_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("news_articles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "symbol",
            sa.String(length=16),
            sa.ForeignKey("tickers.symbol", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("model_name", sa.String(length=64), nullable=False),
        sa.Column("catalyst_type", sa.String(length=48), nullable=False),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("materiality_score", sa.Float(), nullable=False),
        sa.Column("priced_in_assessment", sa.String(length=32), nullable=False),
        sa.Column(
            "has_dilution_risk", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "has_regulatory_risk", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "has_going_concern_risk",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "key_facts",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "risk_factors",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("reasoning_summary", sa.Text(), nullable=False),
        sa.Column("llm_confidence", sa.Float(), nullable=False),
        sa.Column(
            "is_synthetic", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "direction IN ('BULLISH', 'BEARISH', 'NEUTRAL', 'MIXED')",
            name="ck_catalyst_direction",
        ),
        sa.UniqueConstraint("article_id", "symbol", name="uq_catalyst_article_symbol"),
    )

    op.create_table(
        "trading_signals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "article_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("news_articles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "catalyst_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("catalyst_analyses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "market_snapshot_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("market_snapshots.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "symbol",
            sa.String(length=16),
            sa.ForeignKey("tickers.symbol", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("signal_type", sa.String(length=16), nullable=False),
        sa.Column("composite_score", sa.Float(), nullable=False),
        sa.Column("confidence_tier", sa.String(length=16), nullable=False),
        sa.Column("credibility_score", sa.Float(), nullable=False),
        sa.Column("novelty_score", sa.Float(), nullable=False),
        sa.Column("reaction_score", sa.Float(), nullable=False),
        sa.Column("volume_score", sa.Float(), nullable=False),
        sa.Column("liquidity_score", sa.Float(), nullable=False),
        sa.Column("risk_safety_score", sa.Float(), nullable=False),
        sa.Column("gate_passed_all", sa.Boolean(), nullable=False),
        sa.Column("gate_audit", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("primary_reason", sa.Text(), nullable=False),
        sa.Column(
            "advisory_only", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "is_synthetic", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("data_source_label", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "signal_type IN ('BUY', 'WATCH', 'AVOID', 'BEARISH')",
            name="ck_trading_signals_type",
        ),
        sa.CheckConstraint(
            "confidence_tier IN ('HIGH', 'MEDIUM', 'LOW')",
            name="ck_trading_signals_confidence_tier",
        ),
        sa.UniqueConstraint("article_id", "symbol", name="uq_signal_article_symbol"),
    )
    op.create_index("idx_signals_created", "trading_signals", ["created_at"])
    op.create_index(
        "idx_signals_type_synthetic",
        "trading_signals",
        ["signal_type", "is_synthetic", "created_at"],
    )
    op.create_index(
        "idx_signals_symbol_created", "trading_signals", ["symbol", "created_at"]
    )

    op.create_table(
        "device_push_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("device_id", sa.String(length=128), unique=True, nullable=False),
        sa.Column("expo_push_token", sa.String(length=255), nullable=True),
        sa.Column("apns_device_token", sa.String(length=255), nullable=True),
        sa.Column("ios_version", sa.String(length=32), nullable=True),
        sa.Column("min_signal_score", sa.Float(), nullable=False, server_default="75.0"),
        sa.Column(
            "signal_types",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[\"BUY\",\"BEARISH\"]'::jsonb"),
        ),
        sa.Column(
            "watchlist_only", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("quiet_hours_start", sa.Integer(), nullable=True),
        sa.Column("quiet_hours_end", sa.Integer(), nullable=True),
        sa.Column(
            "include_synthetic",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    op.create_table(
        "watchlist_items",
        sa.Column("device_id", sa.String(length=128), primary_key=True),
        sa.Column(
            "symbol",
            sa.String(length=16),
            sa.ForeignKey("tickers.symbol", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    op.create_table(
        "notification_deliveries",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "signal_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("trading_signals.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("device_id", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("provider_ticket_id", sa.String(length=128), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "sent_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )


def downgrade() -> None:
    op.drop_table("notification_deliveries")
    op.drop_table("watchlist_items")
    op.drop_table("device_push_tokens")
    op.drop_table("trading_signals")
    op.drop_table("catalyst_analyses")
    op.drop_table("market_snapshots")
    op.drop_table("article_tickers")
    op.drop_table("news_articles")
    op.drop_table("ingestion_cursors")
    op.drop_table("story_clusters")
    op.drop_table("tickers")
