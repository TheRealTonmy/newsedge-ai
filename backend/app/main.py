from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.api.routes.ws import router as ws_router
from app.core.config import get_settings
from app.core.database import dispose_engine, get_session_factory
from app.core.redis import (
    close_redis_client,
    ensure_stream_groups,
    get_redis_client,
)
from app.core.security import RedisRateLimitMiddleware, SecurityHeadersMiddleware
from app.services.ingestion.benzinga import BenzingaAdapter
from app.services.ingestion.finnhub import FinnhubAdapter
from app.services.ingestion.orchestrator import IngestionOrchestrator
from app.services.pipeline.stream_pipeline import StreamPipeline

logger = logging.getLogger(__name__)


async def _background_worker_loop(stop_event: asyncio.Event) -> None:
    """Poll configured live news adapters and drain Redis Streams continuously."""
    settings = get_settings()
    orchestrator = IngestionOrchestrator(
        primary=BenzingaAdapter(settings),
        secondary=FinnhubAdapter(settings),
    )
    pipeline = StreamPipeline(settings)
    redis = get_redis_client()
    session_factory = get_session_factory()

    while not stop_event.is_set():
        try:
            events, _statuses = await orchestrator.poll_once()
            for ev in events:
                await pipeline.enqueue_raw_news(redis, ev)
            async with session_factory() as session:
                await pipeline.drain_all_stages(session, redis, consumer_name="bg-worker")
        except Exception as exc:
            logger.exception("Background worker tick failed: %s", exc)
        await asyncio.sleep(max(5, settings.benzinga_poll_interval_seconds))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    try:
        redis = get_redis_client()
        await ensure_stream_groups(redis)
    except Exception as exc:
        logger.warning("Redis stream bootstrap warning at startup: %s", exc)

    stop_event = asyncio.Event()
    worker_task: asyncio.Task | None = None
    if settings.enable_background_workers:
        worker_task = asyncio.create_task(_background_worker_loop(stop_event))

    yield

    stop_event.set()
    if worker_task is not None:
        worker_task.cancel()
        try:
            await worker_task
        except asyncio.CancelledError:
            pass
    await close_redis_client()
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="NEWSEDGE AI API",
        version="1.0.0",
        description=(
            "Real-time financial news intelligence and advisory-only trading signal engine "
            "(iOS 26.0+ backend). Never executes trades."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RedisRateLimitMiddleware)

    app.include_router(api_router)
    app.include_router(ws_router)
    return app


app = create_app()
