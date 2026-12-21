from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
import redis.asyncio as aioredis
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.redis import (
    CG_DEDUP,
    STREAM_NEWS_RAW,
    STREAM_SIGNALS_GENERATED,
    get_stream_depths,
    xack_event,
    xadd_event,
    xreadgroup_events,
)
from app.models import NewsArticle, StoryCluster, Ticker


EXPECTED_TABLES = {
    "tickers",
    "story_clusters",
    "news_articles",
    "article_tickers",
    "market_snapshots",
    "catalyst_analyses",
    "trading_signals",
    "device_push_tokens",
    "watchlist_items",
    "notification_deliveries",
    "ingestion_cursors",
}


@pytest.mark.asyncio
async def test_all_schema_tables_exist(db_engine: AsyncEngine) -> None:
    async with db_engine.connect() as conn:
        tables = await conn.run_sync(lambda sync_conn: set(inspect(sync_conn).get_table_names()))
    assert EXPECTED_TABLES.issubset(tables)


@pytest.mark.asyncio
async def test_seeded_tickers_have_no_invented_prices(db_session: AsyncSession) -> None:
    result = await db_session.execute(select(Ticker))
    tickers = result.scalars().all()
    assert len(tickers) >= 60
    symbols = {t.symbol for t in tickers}
    assert {"AAPL", "NVDA", "MSFT", "ON", "IT", "SYNP"}.issubset(symbols)
    # Verify Rule 3: no invented market caps seeded
    assert all(t.market_cap is None for t in tickers)


@pytest.mark.asyncio
async def test_news_unique_provider_external_id_constraint(db_session: AsyncSession) -> None:
    cluster = StoryCluster(
        id=uuid.uuid4(),
        canonical_headline="test headline",
        simhash=123456,
        first_seen_at=datetime.now(timezone.utc),
        last_seen_at=datetime.now(timezone.utc),
        article_count=1,
    )
    db_session.add(cluster)
    await db_session.flush()

    article1 = NewsArticle(
        provider="benzinga",
        external_id="bz-999001",
        headline="Unique Test Article",
        source_name="Benzinga",
        source_credibility_tier=1,
        source_credibility_score=0.90,
        published_at=datetime.now(timezone.utc),
        story_cluster_id=cluster.id,
        novelty_score=0.95,
    )
    db_session.add(article1)
    await db_session.commit()

    article2 = NewsArticle(
        provider="benzinga",
        external_id="bz-999001",
        headline="Duplicate Test Article",
        source_name="Benzinga",
        source_credibility_tier=1,
        source_credibility_score=0.90,
        published_at=datetime.now(timezone.utc),
        story_cluster_id=cluster.id,
        novelty_score=0.30,
    )
    db_session.add(article2)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


@pytest.mark.asyncio
async def test_redis_streams_xadd_xreadgroup_xack(redis_client: aioredis.Redis) -> None:
    entry_id = await xadd_event(
        redis_client,
        STREAM_NEWS_RAW,
        {"provider": "synthetic_fixture", "external_id": "test-1", "is_synthetic": True},
    )
    assert entry_id

    depths = await get_stream_depths(redis_client)
    assert depths[STREAM_NEWS_RAW] == 1
    assert depths[STREAM_SIGNALS_GENERATED] == 0

    events = await xreadgroup_events(
        redis_client,
        STREAM_NEWS_RAW,
        CG_DEDUP,
        "test-consumer-1",
        count=5,
        block_ms=100,
    )
    assert len(events) == 1
    read_id, payload = events[0]
    assert read_id == entry_id
    assert payload["external_id"] == "test-1"
    assert payload["is_synthetic"] is True

    acked = await xack_event(redis_client, STREAM_NEWS_RAW, CG_DEDUP, read_id)
    assert acked == 1

    # No duplicate pending delivery on subsequent read
    more = await xreadgroup_events(
        redis_client,
        STREAM_NEWS_RAW,
        CG_DEDUP,
        "test-consumer-1",
        count=5,
        block_ms=50,
    )
    assert more == []
