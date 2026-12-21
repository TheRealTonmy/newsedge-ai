from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db_session
from app.models.news import ArticleTicker, NewsArticle, StoryCluster
from app.schemas.news import (
    NewsArticleOut,
    NewsListResponse,
    TickerLinkOut,
    classify_news_freshness,
)

router = APIRouter(prefix="/news", tags=["news"])


def serialize_article(art: NewsArticle) -> NewsArticleOut:
    cluster_count = art.story_cluster.article_count if art.story_cluster else 1
    news_freshness, lag_seconds = classify_news_freshness(
        provider=art.provider,
        published_at=art.published_at,
        ingested_at=art.ingested_at,
        is_synthetic=art.is_synthetic,
    )
    return NewsArticleOut(
        id=str(art.id),
        provider=art.provider,
        external_id=art.external_id,
        url=art.url,
        headline=art.headline,
        teaser=art.teaser,
        author=art.author,
        source_name=art.source_name,
        source_credibility_tier=art.source_credibility_tier,
        source_credibility_score=art.source_credibility_score,
        published_at=art.published_at,
        ingested_at=art.ingested_at,
        news_freshness=news_freshness,
        ingestion_lag_seconds=lag_seconds,
        story_cluster_id=str(art.story_cluster_id) if art.story_cluster_id else None,
        cluster_article_count=cluster_count,
        novelty_score=art.novelty_score,
        is_recap=art.is_recap,
        is_synthetic=art.is_synthetic,
        data_source_label=art.data_source_label,
        tickers=[
            TickerLinkOut(
                symbol=link.symbol,
                role=link.role,  # type: ignore[arg-type]
                confidence=link.confidence,
                extraction_method=link.extraction_method,
            )
            for link in art.ticker_links
        ],
    )


@router.get("", response_model=NewsListResponse)
async def list_news(
    symbol: Optional[str] = Query(default=None),
    provider: Optional[str] = Query(default=None),
    include_synthetic: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> NewsListResponse:
    conditions = []
    if not include_synthetic:
        conditions.append(NewsArticle.is_synthetic.is_(False))
    if provider:
        conditions.append(NewsArticle.provider == provider.lower().strip())
    if symbol:
        sub = select(ArticleTicker.article_id).where(
            ArticleTicker.symbol == symbol.upper().strip()
        )
        conditions.append(NewsArticle.id.in_(sub))

    total_stmt = select(func.count(NewsArticle.id)).where(*conditions)
    total = int((await session.execute(total_stmt)).scalar() or 0)

    stmt = (
        select(NewsArticle)
        .options(
            selectinload(NewsArticle.ticker_links),
            selectinload(NewsArticle.story_cluster),
        )
        .where(*conditions)
        .order_by(NewsArticle.published_at.desc())
        .limit(limit)
        .offset(offset)
    )
    rows = (await session.execute(stmt)).scalars().all()
    return NewsListResponse(
        items=[serialize_article(a) for a in rows],
        total=total,
        include_synthetic=include_synthetic,
    )


@router.get("/{article_id}", response_model=NewsArticleOut)
async def get_news_article(
    article_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> NewsArticleOut:
    try:
        art_uuid = uuid.UUID(article_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid article ID."
        ) from exc

    stmt = (
        select(NewsArticle)
        .options(
            selectinload(NewsArticle.ticker_links),
            selectinload(NewsArticle.story_cluster),
        )
        .where(NewsArticle.id == art_uuid)
    )
    art = (await session.execute(stmt)).scalar_one_or_none()
    if art is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Article not found.")
    return serialize_article(art)
