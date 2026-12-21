from __future__ import annotations

import os
from collections.abc import AsyncGenerator

import pytest_asyncio
import redis.asyncio as aioredis
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

# Force test environment configuration before importing app modules
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+asyncpg://newsedge:newsedge_local_dev@127.0.0.1:5432/newsedge_test",
)
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6379/15")
os.environ.setdefault("ALLOW_SYNTHETIC_REPLAY", "true")
os.environ.setdefault("ENABLE_BACKGROUND_WORKERS", "false")
os.environ.setdefault("RATE_LIMIT_REQUESTS_PER_MINUTE", "1000")
os.environ["NEWSEDGE_IGNORE_DOTENV"] = "1"

from app.core.config import get_settings
from app.core.redis import ensure_stream_groups
from app.models import Base
from app.scripts.seed_tickers import seed_tickers


@pytest_asyncio.fixture(scope="function")
async def db_engine() -> AsyncGenerator[AsyncEngine, None]:
    settings = get_settings()
    engine = create_async_engine(settings.test_database_url, future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture(scope="function")
async def db_session(db_engine: AsyncEngine) -> AsyncGenerator[AsyncSession, None]:
    session_factory = async_sessionmaker(
        bind=db_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    async with session_factory() as session:
        await seed_tickers(session)
        yield session


@pytest_asyncio.fixture(scope="function")
async def redis_client() -> AsyncGenerator[aioredis.Redis, None]:
    client = aioredis.from_url(
        "redis://127.0.0.1:6379/15",
        decode_responses=True,
    )
    await client.flushdb()
    await ensure_stream_groups(client)
    yield client
    await client.flushdb()
    await client.aclose()
