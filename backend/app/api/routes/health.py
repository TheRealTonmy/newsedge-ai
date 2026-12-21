from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.redis import get_redis_client, get_stream_depths

router = APIRouter(tags=["health"])


@router.get("/health")
async def health_check(session: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    settings = get_settings()

    pg_status = "ok"
    try:
        await session.execute(text("SELECT 1"))
    except Exception:
        pg_status = "error"

    redis_status = "ok"
    stream_depths: dict[str, int] = {}
    discord_ready = settings.discord_configured
    try:
        redis = get_redis_client()
        await redis.ping()
        stream_depths = await get_stream_depths(redis)
        if not discord_ready:
            discord_ready = bool(await redis.hget("discord:config", "webhook_url"))
    except Exception:
        redis_status = "error"

    return {
        "status": "ok" if (pg_status == "ok" and redis_status == "ok") else "degraded",
        "service": "newsedge-ai-backend",
        "architecture_mode": "free_first",
        "active_ai_provider": "gemini",
        "gemini_only_enforced": True,
        "gemini_model": settings.resolved_gemini_model,
        "environment": settings.environment,
        "advisory_only": True,
        "ios_min_version": "26.0",
        "postgres": pg_status,
        "redis": redis_status,
        "stream_depths": stream_depths,
        "providers": {
            "gemini_configured": settings.gemini_configured,
            "free_news_active": settings.enable_free_news_sources,
            "free_market_data_active": settings.enable_free_market_sources,
            "finnhub_configured": settings.finnhub_configured,
            "massive_configured": settings.massive_configured,
            "benzinga_configured": settings.benzinga_configured,
            "openai_configured": False,
        },
        "allow_synthetic_replay": settings.allow_synthetic_replay,
        "discord_phase2_configured": discord_ready,
    }
