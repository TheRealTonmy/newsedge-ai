from __future__ import annotations

import statistics
import uuid
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.database import get_db_session
from app.models.market import MarketSnapshot, Ticker
from app.models.notification import WatchlistItem
from app.models.signal import TradingSignal
from app.schemas.signal import (
    GateCheckResult,
    SignalListResponse,
    SignalOutcomeRow,
    SignalPerformanceResponse,
    SignalType,
    TradingSignalOut,
    VerdictPerformanceStats,
)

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
        risk_level=sig.risk_level,  # type: ignore[arg-type]
        time_horizon=sig.time_horizon,  # type: ignore[arg-type]
        catalyst_type=cat.catalyst_type,
        catalyst_direction=cat.direction,
        priced_in_assessment=cat.priced_in_assessment,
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
        bullish_arguments=list(cat.bullish_arguments or []),
        bearish_arguments=list(cat.bearish_arguments or []),
        invalidation_conditions=list(cat.invalidation_conditions or []),
        has_dilution_risk=cat.has_dilution_risk,
        has_regulatory_risk=cat.has_regulatory_risk,
        has_going_concern_risk=cat.has_going_concern_risk,
        last_price=float(snap.last_price) if (snap and snap.last_price is not None) else None,
        day_change_pct=snap.day_change_pct if snap else None,
        price_move_5m_pct=snap.price_move_5m_pct if snap else None,
        price_move_30m_pct=snap.price_move_30m_pct if snap else None,
        pre_news_price=(
            float(snap.pre_news_price) if (snap and snap.pre_news_price is not None) else None
        ),
        post_news_price_change_pct=snap.post_news_price_change_pct if snap else None,
        pre_news_volume_5m=snap.pre_news_volume_5m if snap else None,
        post_news_volume_5m=snap.post_news_volume_5m if snap else None,
        post_news_volume_ratio=snap.post_news_volume_ratio if snap else None,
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


@router.get("/performance", response_model=SignalPerformanceResponse)
async def signal_performance(
    include_synthetic: bool = Query(default=False),
    min_maturity_minutes: int = Query(default=5, ge=0, le=1440),
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_db_session),
) -> SignalPerformanceResponse:
    """Honest historical signal performance computed strictly from recorded market snapshots.

    RULE 3: Never invents win rates or returns. Signals without a recorded entry price or
    without a subsequent real MarketSnapshot (>= min_maturity_minutes later) remain pending.
    """
    if get_settings().is_production:
        include_synthetic = False

    sig_cond = [] if include_synthetic else [TradingSignal.is_synthetic.is_(False)]
    signals = (
        await session.execute(
            select(TradingSignal)
            .options(selectinload(TradingSignal.market_snapshot))
            .where(*sig_cond)
            .order_by(TradingSignal.created_at.desc())
            .limit(limit)
        )
    ).scalars().all()

    symbols = sorted({s.symbol for s in signals})
    snaps_by_symbol: dict[str, list[MarketSnapshot]] = {sym: [] for sym in symbols}
    if symbols:
        snap_cond = [
            MarketSnapshot.symbol.in_(symbols),
            MarketSnapshot.last_price.is_not(None),
        ]
        if not include_synthetic:
            snap_cond.append(MarketSnapshot.is_synthetic.is_(False))
        snap_rows = (
            await session.execute(
                select(MarketSnapshot)
                .where(*snap_cond)
                .order_by(MarketSnapshot.captured_at.desc())
            )
        ).scalars().all()
        for snap in snap_rows:
            snaps_by_symbol.setdefault(snap.symbol, []).append(snap)

    verdict_buckets: dict[SignalType, list[SignalOutcomeRow]] = {
        "BUY": [],
        "BEARISH": [],
        "WATCH": [],
        "AVOID": [],
    }
    recent_outcomes: list[SignalOutcomeRow] = []

    for sig in signals:
        entry_snap = sig.market_snapshot
        entry_price = (
            float(entry_snap.last_price)
            if (entry_snap is not None and entry_snap.last_price is not None)
            else None
        )
        # Look-ahead guard: reject entry snapshots timestamped > 30s AFTER signal creation
        if entry_snap is not None and entry_price is not None:
            entry_eff_ts = entry_snap.as_of_timestamp or entry_snap.captured_at
            max_entry_ts = sig.created_at + timedelta(seconds=30)
            if entry_eff_ts > max_entry_ts or entry_snap.captured_at > max_entry_ts:
                entry_price = None

        maturity_cutoff = sig.created_at + timedelta(minutes=min_maturity_minutes)

        # Post-signal stale/delayed-quote guard: BOTH captured_at and effective as_of_timestamp
        # must be >= maturity_cutoff; pick the EARLIEST matured snapshot for consistent horizon.
        matured_candidates: list[MarketSnapshot] = []
        for cand in snaps_by_symbol.get(sig.symbol, []):
            if cand.id == sig.market_snapshot_id:
                continue
            if cand.is_synthetic != sig.is_synthetic:
                continue
            cand_eff_ts = cand.as_of_timestamp or cand.captured_at
            if cand.captured_at >= maturity_cutoff and cand_eff_ts >= maturity_cutoff:
                matured_candidates.append(cand)

        later_snap: MarketSnapshot | None = (
            min(matured_candidates, key=lambda c: c.as_of_timestamp or c.captured_at)
            if matured_candidates
            else None
        )

        latest_price: float | None = None
        return_pct: float | None = None
        directional_correct: bool | None = None
        estimated_cost_bps: float | None = None
        net_return_pct: float | None = None
        net_directional_correct: bool | None = None
        elapsed_min: int | None = None
        latest_freshness: str | None = None

        if entry_price is None or entry_price <= 0:
            row_status = "no_entry_price"
        elif later_snap is None or later_snap.last_price is None:
            row_status = "awaiting_post_snapshot"
        else:
            row_status = "evaluated"
            latest_price = float(later_snap.last_price)
            return_pct = round(((latest_price - entry_price) / entry_price) * 100.0, 3)
            elapsed_min = max(
                0, int((later_snap.captured_at - sig.created_at).total_seconds() // 60)
            )
            latest_freshness = later_snap.data_freshness
            if sig.signal_type == "BUY":
                directional_correct = return_pct > 0
            elif sig.signal_type == "BEARISH":
                directional_correct = return_pct < 0

            # Round-trip spread + slippage cost model
            spreads: list[float] = []
            if entry_snap is not None and entry_snap.bid_ask_spread_pct is not None:
                spreads.append(float(entry_snap.bid_ask_spread_pct))
            if later_snap.bid_ask_spread_pct is not None:
                spreads.append(float(later_snap.bid_ask_spread_pct))
            if spreads:
                avg_spread_pct = sum(spreads) / len(spreads)
                estimated_cost_bps = round(max(10.0, (avg_spread_pct + 0.05) * 100.0), 1)
            else:
                entry_session = (entry_snap.market_session if entry_snap else None) or "regular"
                estimated_cost_bps = 35.0 if entry_session != "regular" else 20.0

            if sig.signal_type == "BUY":
                directional_gross = return_pct
            elif sig.signal_type == "BEARISH":
                directional_gross = -return_pct
            else:
                directional_gross = return_pct

            net_return_pct = round(directional_gross - (estimated_cost_bps / 100.0), 3)
            if sig.signal_type in ("BUY", "BEARISH"):
                net_directional_correct = net_return_pct > 0

        row = SignalOutcomeRow(
            signal_id=str(sig.id),
            symbol=sig.symbol,
            signal_type=sig.signal_type,  # type: ignore[arg-type]
            composite_score=sig.composite_score,
            risk_level=sig.risk_level,  # type: ignore[arg-type]
            time_horizon=sig.time_horizon,  # type: ignore[arg-type]
            entry_price=entry_price,
            latest_price=latest_price,
            return_pct=return_pct,
            directional_correct=directional_correct,
            estimated_cost_bps=estimated_cost_bps,
            net_return_pct=net_return_pct,
            net_directional_correct=net_directional_correct,
            elapsed_minutes=elapsed_min,
            status=row_status,  # type: ignore[arg-type]
            latest_data_freshness=latest_freshness,
            is_synthetic=sig.is_synthetic,
            data_source_label=sig.data_source_label,
            created_at=sig.created_at,
        )
        verdict_buckets[sig.signal_type].append(row)  # type: ignore[index]
        recent_outcomes.append(row)

    by_verdict: list[VerdictPerformanceStats] = []
    total_evaluated = 0
    for verdict in ("BUY", "BEARISH", "WATCH", "AVOID"):
        rows_for_v = verdict_buckets[verdict]  # type: ignore[index]
        eval_rows = [r for r in rows_for_v if r.status == "evaluated" and r.return_pct is not None]
        total_evaluated += len(eval_rows)
        returns = [r.return_pct for r in eval_rows if r.return_pct is not None]
        net_returns = [r.net_return_pct for r in eval_rows if r.net_return_pct is not None]
        costs = [r.estimated_cost_bps for r in eval_rows if r.estimated_cost_bps is not None]
        dir_rows = [r for r in eval_rows if r.directional_correct is not None]
        net_dir_rows = [r for r in eval_rows if r.net_directional_correct is not None]
        hit_rate = (
            round(
                (sum(1 for r in dir_rows if r.directional_correct) / len(dir_rows)) * 100.0,
                1,
            )
            if dir_rows
            else None
        )
        net_hit_rate = (
            round(
                (sum(1 for r in net_dir_rows if r.net_directional_correct) / len(net_dir_rows))
                * 100.0,
                1,
            )
            if net_dir_rows
            else None
        )
        avg_cost_bps = round(sum(costs) / len(costs), 1) if costs else 20.0
        by_verdict.append(
            VerdictPerformanceStats(
                signal_type=verdict,  # type: ignore[arg-type]
                total_count=len(rows_for_v),
                evaluated_count=len(eval_rows),
                directional_hit_rate_pct=hit_rate,
                avg_return_pct=round(sum(returns) / len(returns), 3) if returns else None,
                median_return_pct=round(statistics.median(returns), 3) if returns else None,
                avg_net_return_pct=(
                    round(sum(net_returns) / len(net_returns), 3) if net_returns else None
                ),
                net_hit_rate_pct=net_hit_rate,
                assumed_round_trip_cost_bps=avg_cost_bps,
            )
        )

    methodology_note = (
        "Advisory observational tracking only — NOT a historical trading backtest and makes zero "
        "profitability claims. Live performance excludes all synthetic events by default; outcomes "
        "are computed strictly from recorded signal-time entry prices versus subsequent market "
        f"snapshots captured >= {min_maturity_minutes}m later."
    )
    slippage_model_note = (
        "Net returns deduct round-trip bid-ask spread crossing + 5 bps slippage (min 10 bps) "
        "when L1 quotes are recorded, or 20 bps (regular session) / 35 bps (extended hours) "
        "on free OHLCV feeds. Look-ahead guard rejects post-dated entries and stale/delayed exit quotes. "
        "Observational results make zero profitability claims."
    )
    return SignalPerformanceResponse(
        include_synthetic=include_synthetic,
        total_signals=len(recent_outcomes),
        evaluated_signals=total_evaluated,
        min_maturity_minutes=min_maturity_minutes,
        by_verdict=by_verdict,
        recent_outcomes=recent_outcomes,
        methodology_note=methodology_note,
        look_ahead_guard_enforced=True,
        slippage_model_note=slippage_model_note,
        advisory_only=True,
    )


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
