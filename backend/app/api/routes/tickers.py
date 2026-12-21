from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.routes.news import serialize_article
from app.api.routes.signals import serialize_signal
from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.redis import get_redis_client
from app.models.market import MarketSnapshot, Ticker
from app.models.news import ArticleTicker, NewsArticle
from app.models.signal import TradingSignal
from app.schemas.market import TickerOut
from app.services.market.router import MarketDataRouter

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/tickers", tags=["tickers"])


@router.get("", response_model=list[TickerOut])
async def list_tickers(
    q: Optional[str] = Query(default=None),
    include_synthetic: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    session: AsyncSession = Depends(get_db_session),
) -> list[TickerOut]:
    sig_cond = [TradingSignal.is_synthetic.is_(False)] if not include_synthetic else []
    count_sub = (
        select(
            TradingSignal.symbol,
            func.count(TradingSignal.id).label("cnt"),
        )
        .where(*sig_cond)
        .group_by(TradingSignal.symbol)
        .subquery()
    )

    stmt = (
        select(Ticker, func.coalesce(count_sub.c.cnt, 0))
        .outerjoin(count_sub, count_sub.c.symbol == Ticker.symbol)
        .where(Ticker.is_active.is_(True))
    )
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Ticker.symbol.ilike(needle),
                Ticker.company_name.ilike(needle),
                Ticker.sector.ilike(needle),
            )
        )
    stmt = stmt.order_by(Ticker.symbol.asc()).limit(limit)
    rows = (await session.execute(stmt)).all()
    return [
        TickerOut(
            symbol=t.symbol,
            company_name=t.company_name,
            exchange=t.exchange,
            sector=t.sector,
            market_cap=float(t.market_cap) if t.market_cap is not None else None,
            requires_qualifier=t.requires_qualifier,
            is_active=t.is_active,
            signal_count=int(cnt),
        )
        for t, cnt in rows
    ]


@router.get("/{symbol}/overview")
async def ticker_overview(
    symbol: str,
    include_synthetic: bool = Query(default=False),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    sym = symbol.upper().strip()
    ticker = await session.get(Ticker, sym)
    if ticker is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticker not found.")

    snap_cond = [MarketSnapshot.symbol == sym]
    sig_cond = [TradingSignal.symbol == sym]
    if not include_synthetic:
        snap_cond.append(MarketSnapshot.is_synthetic.is_(False))
        sig_cond.append(TradingSignal.is_synthetic.is_(False))

    snap = (
        await session.execute(
            select(MarketSnapshot)
            .where(*snap_cond)
            .order_by(MarketSnapshot.captured_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    signals = (
        await session.execute(
            select(TradingSignal)
            .options(
                selectinload(TradingSignal.article),
                selectinload(TradingSignal.catalyst),
                selectinload(TradingSignal.market_snapshot),
            )
            .where(*sig_cond)
            .order_by(TradingSignal.created_at.desc())
            .limit(20)
        )
    ).scalars().all()

    art_sub = select(ArticleTicker.article_id).where(ArticleTicker.symbol == sym)
    news_cond = [NewsArticle.id.in_(art_sub)]
    if not include_synthetic:
        news_cond.append(NewsArticle.is_synthetic.is_(False))
    news_rows = (
        await session.execute(
            select(NewsArticle)
            .options(
                selectinload(NewsArticle.ticker_links),
                selectinload(NewsArticle.story_cluster),
            )
            .where(*news_cond)
            .order_by(NewsArticle.published_at.desc())
            .limit(20)
        )
    ).scalars().all()

    snapshot_out = None
    if snap is not None:
        snapshot_out = {
            "symbol": snap.symbol,
            "provider": snap.provider,
            "captured_at": snap.captured_at.isoformat(),
            "market_session": snap.market_session,
            "last_price": float(snap.last_price) if snap.last_price is not None else None,
            "prev_close": float(snap.prev_close) if snap.prev_close is not None else None,
            "vwap": float(snap.vwap) if snap.vwap is not None else None,
            "atr_14": float(snap.atr_14) if snap.atr_14 is not None else None,
            "bid_ask_spread_pct": snap.bid_ask_spread_pct,
            "rvol": snap.rvol,
            "day_change_pct": snap.day_change_pct,
            "avg_daily_dollar_volume_20d": (
                float(snap.avg_daily_dollar_volume_20d)
                if snap.avg_daily_dollar_volume_20d is not None
                else None
            ),
            "data_freshness": snap.data_freshness,
            "delay_minutes": snap.delay_minutes,
            "as_of_timestamp": snap.as_of_timestamp.isoformat() if snap.as_of_timestamp else None,
            "served_from_cache": snap.served_from_cache,
            "cache_age_seconds": snap.cache_age_seconds,
            "is_synthetic": snap.is_synthetic,
            "data_source_label": snap.data_source_label,
        }
    elif sym != "SYNP":
        try:
            live_snap = await MarketDataRouter(get_settings()).fetch_ticker_snapshot(
                sym, redis=get_redis_client()
            )
            if live_snap is not None:
                snapshot_out = {
                    "symbol": live_snap.symbol,
                    "provider": live_snap.provider,
                    "captured_at": live_snap.captured_at.isoformat(),
                    "market_session": live_snap.market_session,
                    "last_price": live_snap.last_price,
                    "prev_close": live_snap.prev_close,
                    "vwap": live_snap.vwap,
                    "atr_14": live_snap.atr_14,
                    "bid_ask_spread_pct": live_snap.bid_ask_spread_pct,
                    "rvol": live_snap.rvol,
                    "day_change_pct": live_snap.day_change_pct,
                    "avg_daily_dollar_volume_20d": live_snap.avg_daily_dollar_volume_20d,
                    "data_freshness": live_snap.data_freshness,
                    "delay_minutes": live_snap.delay_minutes,
                    "as_of_timestamp": (
                        live_snap.as_of_timestamp.isoformat()
                        if live_snap.as_of_timestamp
                        else None
                    ),
                    "served_from_cache": live_snap.served_from_cache,
                    "cache_age_seconds": live_snap.cache_age_seconds,
                    "is_synthetic": False,
                    "data_source_label": None,
                }
        except Exception as exc:
            logger.debug("On-demand market snapshot fetch failed for %s: %s", sym, exc)

    return {
        "ticker": TickerOut(
            symbol=ticker.symbol,
            company_name=ticker.company_name,
            exchange=ticker.exchange,
            sector=ticker.sector,
            market_cap=float(ticker.market_cap) if ticker.market_cap is not None else None,
            requires_qualifier=ticker.requires_qualifier,
            is_active=ticker.is_active,
            signal_count=len(signals),
        ).model_dump(),
        "latest_snapshot": snapshot_out,
        "signals": [serialize_signal(s, ticker.company_name).model_dump(mode="json") for s in signals],
        "news": [serialize_article(n).model_dump(mode="json") for n in news_rows],
        "include_synthetic": include_synthetic,
    }
