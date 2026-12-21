"""Free-first architecture: plugin news providers, market freshness, Gemini catalyst fields.

Revision ID: 0002_free_first_architecture
Revises: 0001_initial_newsedge_schema
Create Date: 2026-12-21
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_free_first_architecture"
down_revision = "0001_initial_newsedge_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Relax news_articles provider CHECK so any plugin provider persists cleanly
    op.drop_constraint("ck_news_articles_provider", "news_articles", type_="check")
    op.create_check_constraint(
        "ck_news_articles_provider_nonempty",
        "news_articles",
        "char_length(provider) >= 2",
    )

    # 2. Add strict market data freshness & cache metadata columns
    op.add_column(
        "market_snapshots",
        sa.Column(
            "data_freshness",
            sa.String(length=24),
            nullable=False,
            server_default="real_time",
        ),
    )
    op.add_column(
        "market_snapshots",
        sa.Column("delay_minutes", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "market_snapshots",
        sa.Column("as_of_timestamp", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "market_snapshots",
        sa.Column(
            "served_from_cache",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "market_snapshots",
        sa.Column("cache_age_seconds", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_check_constraint(
        "ck_market_snapshots_freshness",
        "market_snapshots",
        "data_freshness IN ('real_time', 'delayed', 'cached', 'synthetic', 'unavailable')",
    )

    # 3. Add enriched Gemini catalyst analysis columns
    op.add_column(
        "catalyst_analyses",
        sa.Column("sentiment_score", sa.Float(), nullable=False, server_default="0.0"),
    )
    op.add_column(
        "catalyst_analyses",
        sa.Column(
            "is_breaking_news",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )
    op.add_column(
        "catalyst_analyses",
        sa.Column(
            "urgency_tier",
            sa.String(length=24),
            nullable=False,
            server_default="STANDARD",
        ),
    )
    op.add_column(
        "catalyst_analyses",
        sa.Column("stock_impact_score", sa.Float(), nullable=False, server_default="50.0"),
    )
    op.add_column(
        "catalyst_analyses",
        sa.Column(
            "is_official_announcement",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "catalyst_analyses",
        sa.Column(
            "is_market_moving",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "catalyst_analyses",
        sa.Column(
            "served_from_cache",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("catalyst_analyses", "served_from_cache")
    op.drop_column("catalyst_analyses", "is_market_moving")
    op.drop_column("catalyst_analyses", "is_official_announcement")
    op.drop_column("catalyst_analyses", "stock_impact_score")
    op.drop_column("catalyst_analyses", "urgency_tier")
    op.drop_column("catalyst_analyses", "is_breaking_news")
    op.drop_column("catalyst_analyses", "sentiment_score")

    op.drop_constraint(
        "ck_market_snapshots_freshness", "market_snapshots", type_="check"
    )
    op.drop_column("market_snapshots", "cache_age_seconds")
    op.drop_column("market_snapshots", "served_from_cache")
    op.drop_column("market_snapshots", "as_of_timestamp")
    op.drop_column("market_snapshots", "delay_minutes")
    op.drop_column("market_snapshots", "data_freshness")

    op.drop_constraint(
        "ck_news_articles_provider_nonempty", "news_articles", type_="check"
    )
    op.create_check_constraint(
        "ck_news_articles_provider",
        "news_articles",
        "provider IN ('benzinga', 'finnhub', 'synthetic_fixture')",
    )
