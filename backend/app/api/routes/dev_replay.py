from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.redis import get_redis_client
from app.models.news import NewsArticle, StoryCluster
from app.schemas.news import SYNTHETIC_DATA_LABEL
from app.services.ingestion.synthetic import build_synthetic_replay_suite
from app.services.pipeline.stream_pipeline import StreamPipeline

router = APIRouter(prefix="/dev", tags=["developer"])


@router.post("/replay")
async def run_synthetic_replay(
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Inject clearly labeled [SYNTHETIC TEST DATA] fixtures through the real Redis Streams pipeline."""
    settings = get_settings()
    if settings.is_production or not settings.allow_synthetic_replay:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Synthetic replay is disabled in this environment.",
        )

    syn_cluster_ids = select(NewsArticle.story_cluster_id).where(
        NewsArticle.is_synthetic.is_(True),
        NewsArticle.story_cluster_id.is_not(None),
    )
    await session.execute(
        delete(StoryCluster).where(
            or_(
                StoryCluster.canonical_headline.like("[synthetic] %"),
                StoryCluster.id.in_(syn_cluster_ids),
            )
        )
    )
    await session.commit()

    redis = get_redis_client()
    pipeline = StreamPipeline(settings)
    fixtures = build_synthetic_replay_suite()
    for event in fixtures:
        await pipeline.enqueue_raw_news(redis, event)

    summary = await pipeline.drain_all_stages(session, redis, consumer_name="dev-replay")
    return {
        "status": "completed",
        "is_synthetic": True,
        "data_source_label": SYNTHETIC_DATA_LABEL,
        "fixtures_enqueued": len(fixtures),
        "pipeline_summary": summary,
    }
