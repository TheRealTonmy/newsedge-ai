from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db_session
from app.models.market import Ticker
from app.models.notification import WatchlistItem
from app.models.signal import TradingSignal
from app.schemas.signal import GateCheckResult, SignalListResponse, TradingSignalOut

router = APIRouter(prefix="/signals", tags=["signals"])


def serialize_signal(sig: TradingSignal, company_name: str | None = None) -> TradingSignalOut:
    snap = sig.market_snapshot
    cat = sig.catalyst
    art = sig.article
    parsed_audit = {
        key: GateCheckResult.model_validate(val)
        for key, val in (sig.gate_audit or {}).items()
    }
    return TradingSignalOut(
        id=str(sig.id),
        article_id=str(sig.article_id),
        catalyst_id=str(sig.catalyst_id),
        market_snapshot_id=str(sig.market_snapshot_id) if sig.market_snapshot_id else None,
        symbol=sig.symbol,
        company_name=company_name,
        headline=art.headline,
        source_name=art.source_name,
        source_url=art.url,
        ai_provider_model=cat.model_name,
        signal_type=sig.signal_type,  # type: ignore[arg-type]
        composite_score=sig.composite_score,
        confidence_tier=sig.confidence_tier,  # type: ignore[arg-type]
        catalyst_type=cat.catalyst_type,
        catalyst_direction=cat.direction,
        materiality_score=cat.materiality_score,
        sentiment_score=cat.sentiment_score,
        is_breaking_news=cat.is_breaking_news,
        urgency_tier=cat.urgency_tier,
        stock_impact_score=cat.stock_impact_score,
        is_official_announcement=cat.is_official_announcement,
        is_market_moving=cat.is_market_moving,
        credibility_score=sig.credibility_score,
        novelty_score=sig.novelty_score,
        reaction_score=sig.reaction_score,
        volume_score=sig.volume_score,
        liquidity_score=sig.liquidity_score,
        risk_safety_score=sig.risk_safety_score,
        gate_passed_all=sig.gate_passed_all,
        gate_audit=parsed_audit,
        primary_reason=sig.primary_reason,
        reasoning_summary=cat.reasoning_summary,
        key_facts=list(cat.key_facts or []),
        risk_factors=list(cat.risk_factors or []),
        has_dilution_risk=cat.has_dilution_risk,
        has_regulatory_risk=cat.has_regulatory_risk,
        has_going_concern_risk=cat.has_going_concern_risk,
        last_price=float(snap.last_price) if (snap and snap.last_price is not None) else None,
        day_change_pct=snap.day_change_pct if snap else None,
        price_move_5m_pct=snap.price_move_5m_pct if snap else None,
        price_move_30m_pct=snap.price_move_30m_pct if snap else None,
        rvol=snap.rvol if snap else None,
        bid_ask_spread_pct=snap.bid_ask_spread_pct if snap else None,
        avg_daily_dollar_volume_20d=(
            float(snap.avg_daily_dollar_volume_20d)
            if (snap and snap.avg_daily_dollar_volume_20d is not None)
            else None
        ),
        market_session=snap.market_session if snap else None,
        market_data_provider=snap.provider if snap else None,
        data_freshness=snap.data_freshness if snap else "unavailable",
        delay_minutes=snap.delay_minutes if snap else 0,
        served_from_cache=snap.served_from_cache if snap else False,
        cache_age_seconds=snap.cache_age_seconds if snap else 0,
        advisory_only=True,
        is_synthetic=sig.is_synthetic,
        data_source_label=sig.data_source_label,
        created_at=sig.created_at,
    )


@router.get("", response_model=SignalListResponse)
async def list_signals(
    signal_type: Optional[str] = Query(default=None),
    symbol: Optional[str] = Query(default=None),
    min_score: float = Query(default=0.0, ge=0.0, le=100.0),
    watchlist_device_id: Optional[str] = Query(default=None),
    include_synthetic: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> SignalListResponse:
    conditions = [TradingSignal.composite_score >= min_score]
    if not include_synthetic:
        conditions.append(TradingSignal.is_synthetic.is_(False))
    if signal_type and signal_type.upper() in ("BUY", "WATCH", "AVOID", "BEARISH"):
        conditions.append(TradingSignal.signal_type == signal_type.upper())
    if symbol:
        conditions.append(TradingSignal.symbol == symbol.upper().strip())
    if watchlist_device_id:
        watch_sub = select(WatchlistItem.symbol).where(
            WatchlistItem.device_id == watchlist_device_id.strip()
        )
        conditions.append(TradingSignal.symbol.in_(watch_sub))

    total_stmt = select(func.count(TradingSignal.id)).where(*conditions)
    total = int((await session.execute(total_stmt)).scalar() or 0)

    stmt = (
        select(TradingSignal, Ticker.company_name)
        .outerjoin(Ticker, Ticker.symbol == TradingSignal.symbol)
        .options(
            selectinload(TradingSignal.article),
            selectinload(TradingSignal.catalyst),
            selectinload(TradingSignal.market_snapshot),
        )
        .where(*conditions)
        .order_by(TradingSignal.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    rows = (await session.execute(stmt)).all()
    items = [serialize_signal(sig, company_name) for sig, company_name in rows]
    return SignalListResponse(items=items, total=total, include_synthetic=include_synthetic)


@router.get("/{signal_id}", response_model=TradingSignalOut)
async def get_signal(
    signal_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> TradingSignalOut:
    try:
        sig_uuid = uuid.UUID(signal_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid signal ID."
        ) from exc

    stmt = (
        select(TradingSignal, Ticker.company_name)
        .outerjoin(Ticker, Ticker.symbol == TradingSignal.symbol)
        .options(
            selectinload(TradingSignal.article),
            selectinload(TradingSignal.catalyst),
            selectinload(TradingSignal.market_snapshot),
        )
        .where(TradingSignal.id == sig_uuid)
    )
    row = (await session.execute(stmt)).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Signal not found.")
    sig, company_name = row
    return serialize_signal(sig, company_name)
