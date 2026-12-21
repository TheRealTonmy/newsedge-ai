"""Add pre/post-news reaction fields, bull/bear/invalidation analysis, risk/horizon, and per-ticker alerts.

Revision ID: 0003_signal_enrichment
Revises: 0002_free_first_architecture
Create Date: 2026-12-21
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_signal_enrichment"
down_revision = "0002_free_first_architecture"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Pre-news vs. post-news market comparison columns on market_snapshots
    op.add_column(
        "market_snapshots",
        sa.Column("pre_news_price", sa.Numeric(14, 4), nullable=True),
    )
    op.add_column(
        "market_snapshots",
        sa.Column("post_news_price_change_pct", sa.Float(), nullable=True),
    )
    op.add_column(
        "market_snapshots",
        sa.Column("pre_news_volume_5m", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "market_snapshots",
        sa.Column("post_news_volume_5m", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "market_snapshots",
        sa.Column("post_news_volume_ratio", sa.Float(), nullable=True),
    )

    # 2. Bullish arguments, bearish arguments, and invalidation conditions on catalyst_analyses
    op.add_column(
        "catalyst_analyses",
        sa.Column(
            "bullish_arguments",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "catalyst_analyses",
        sa.Column(
            "bearish_arguments",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "catalyst_analyses",
        sa.Column(
            "invalidation_conditions",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )

    # 3. Deterministic risk_level and time_horizon on trading_signals
    op.add_column(
        "trading_signals",
        sa.Column(
            "risk_level",
            sa.String(length=16),
            nullable=False,
            server_default="MODERATE",
        ),
    )
    op.add_column(
        "trading_signals",
        sa.Column(
            "time_horizon",
            sa.String(length=24),
            nullable=False,
            server_default="SWING_1_5D",
        ),
    )
    op.create_check_constraint(
        "ck_trading_signals_risk_level",
        "trading_signals",
        "risk_level IN ('LOW', 'MODERATE', 'HIGH', 'EXTREME')",
    )
    op.create_check_constraint(
        "ck_trading_signals_time_horizon",
        "trading_signals",
        "time_horizon IN ('INTRADAY', 'SWING_1_5D', 'MULTI_WEEK', 'EVENT_DRIVEN')",
    )

    # 4. Per-ticker alert subscriptions on device_push_tokens
    op.add_column(
        "device_push_tokens",
        sa.Column(
            "alert_tickers",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("device_push_tokens", "alert_tickers")

    op.drop_constraint(
        "ck_trading_signals_time_horizon", "trading_signals", type_="check"
    )
    op.drop_constraint(
        "ck_trading_signals_risk_level", "trading_signals", type_="check"
    )
    op.drop_column("trading_signals", "time_horizon")
    op.drop_column("trading_signals", "risk_level")

    op.drop_column("catalyst_analyses", "invalidation_conditions")
    op.drop_column("catalyst_analyses", "bearish_arguments")
    op.drop_column("catalyst_analyses", "bullish_arguments")

    op.drop_column("market_snapshots", "post_news_volume_ratio")
    op.drop_column("market_snapshots", "post_news_volume_5m")
    op.drop_column("market_snapshots", "pre_news_volume_5m")
    op.drop_column("market_snapshots", "post_news_price_change_pct")
    op.drop_column("market_snapshots", "pre_news_price")
