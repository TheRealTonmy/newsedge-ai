from __future__ import annotations

from app.schemas.market import MarketSnapshotData
from app.schemas.signal import (
    CatalystExtraction,
    GateCheckResult,
    SignalEvaluationResult,
)

_BEARISH_CATALYST_TYPES = {
    "DILUTION_OFFERING",
    "SEC_LEGAL_PROBE",
    "FDA_CRL_REJECTION",
    "EARNINGS_MISS_CUT",
    "GUIDANCE_DOWNGRADE",
}

_GATE_WEIGHTS = {
    "credibility": 0.18,
    "novelty": 0.17,
    "reaction": 0.20,
    "volume": 0.15,
    "liquidity": 0.15,
    "risk_safety": 0.15,
}


class SignalEngine:
    """Deterministic 6-Gate Quantitative Signal Engine.

    CORE SAFETY GUARANTEE (Rules 5, 6, 7):
    - Never executes trades (`advisory_only=True`).
    - Never emits `BUY` from a positive headline alone.
    - All 6 gates must pass AND materiality >= 72 AND ticker_role == 'primary'
      AND composite_score >= 75.0 to emit `BUY`.
    """

    def evaluate(
        self,
        *,
        source_credibility_score: float,
        source_name: str,
        novelty_score: float,
        is_recap: bool,
        catalyst: CatalystExtraction,
        snapshot: MarketSnapshotData | None,
        ticker_role: str = "primary",
        conflicting_bearish_reasons: list[str] | None = None,
    ) -> SignalEvaluationResult:
        # ------------------------------------------------------------------
        # Gate 1: Source Credibility
        # ------------------------------------------------------------------
        cred_score = _clamp01(source_credibility_score)
        is_rumor = catalyst.catalyst_type == "RUMOR_UNVERIFIED"
        g1_passed = cred_score >= 0.75 and not is_rumor
        if is_rumor:
            g1_detail = f"Source '{source_name}' flagged as unverified rumor."
            cred_score = min(cred_score, 0.30)
        elif g1_passed:
            g1_detail = f"Verified source '{source_name}' (credibility {cred_score:.0%})."
        else:
            g1_detail = (
                f"Source '{source_name}' credibility {cred_score:.0%} is below 75% threshold."
            )

        # ------------------------------------------------------------------
        # Gate 2: News Novelty
        # ------------------------------------------------------------------
        nov_score = _clamp01(novelty_score)
        fresh_enough = catalyst.priced_in_assessment in (
            "FRESH_CATALYST",
            "PARTIALLY_PRICED_IN",
        )
        g2_passed = nov_score >= 0.70 and not is_recap and fresh_enough
        if is_recap or catalyst.priced_in_assessment == "STALE_RECAP":
            g2_detail = "Headline is a retrospective recap/stale article."
            nov_score = min(nov_score, 0.25)
        elif not fresh_enough:
            g2_detail = f"Catalyst assessed as {catalyst.priced_in_assessment}."
            nov_score = min(nov_score, 0.45)
        elif g2_passed:
            g2_detail = f"Fresh novel catalyst (novelty {nov_score:.0%})."
        else:
            g2_detail = f"Novelty {nov_score:.0%} is below 70% threshold (possible duplicate)."

        # ------------------------------------------------------------------
        # Gate 3: Market Reaction & Anti-Chasing
        # ------------------------------------------------------------------
        chasing_trap = False
        hard_chasing_avoid = False
        sell_the_news = False
        g3_passed = False
        reaction_score = 0.0

        if snapshot is None or snapshot.last_price is None or snapshot.last_price <= 0:
            g3_detail = "Awaiting live market snapshot confirmation (no price tape)."
        elif snapshot.market_session == "closed" and not snapshot.is_synthetic:
            g3_passed = False
            reaction_score = 0.35
            g3_detail = (
                "US market session closed — awaiting live session price confirmation."
            )
        elif (
            snapshot.price_move_5m_pct is None
            and snapshot.price_move_30m_pct is None
            and snapshot.post_news_price_change_pct is None
        ):
            g3_passed = False
            reaction_score = 0.25
            g3_detail = "No intraday price reaction bars available."
        else:
            raw_5m = snapshot.price_move_5m_pct
            raw_30m = snapshot.price_move_30m_pct
            raw_post = snapshot.post_news_price_change_pct
            move_5m = raw_5m if raw_5m is not None else 0.0
            move_30m = raw_30m if raw_30m is not None else 0.0
            day_chg = snapshot.day_change_pct or 0.0
            rvol_val = snapshot.rvol or 0.0
            eff_short = raw_post if raw_post is not None else raw_5m
            vwap_dist_atr: float | None = None
            if snapshot.vwap and snapshot.atr_14 and snapshot.atr_14 > 0:
                vwap_dist_atr = abs(snapshot.last_price - snapshot.vwap) / snapshot.atr_14

            if move_30m > 22.0 or day_chg > 30.0:
                chasing_trap = True
                hard_chasing_avoid = True
                reaction_score = 0.15
                g3_detail = (
                    f"Parabolic chasing trap: 30m move {move_30m:+.1f}%, "
                    f"day {day_chg:+.1f}% exceeds safe entry limits."
                )
            elif move_30m > 18.0 or day_chg > 25.0 or (vwap_dist_atr is not None and vwap_dist_atr > 3.0):
                chasing_trap = True
                reaction_score = 0.30
                g3_detail = (
                    f"Extended price action (30m {move_30m:+.1f}%, "
                    f"VWAP dist {vwap_dist_atr:.1f} ATR) triggers anti-chasing guard."
                    if vwap_dist_atr is not None
                    else f"Extended price action (30m {move_30m:+.1f}%, day {day_chg:+.1f}%)."
                )
            elif (
                catalyst.priced_in_assessment == "PARTIALLY_PRICED_IN"
                and (day_chg > 12.0 or move_30m > 10.0)
            ):
                chasing_trap = True
                reaction_score = 0.35
                g3_detail = (
                    f"Partially priced-in extended run (30m {move_30m:+.1f}%, "
                    f"day {day_chg:+.1f}%) triggers anti-chasing guard."
                )
            elif (
                catalyst.direction == "BULLISH"
                and raw_post is not None
                and raw_post <= -2.0
                and rvol_val >= 1.5
            ):
                sell_the_news = True
                reaction_score = 0.10
                g3_detail = (
                    f"Sell-the-news rejection: stock dropped {raw_post:.1f}% post-news on {rvol_val:.1f}x RVOL."
                )
            elif catalyst.direction == "BULLISH" and raw_5m is not None and raw_5m < -2.0 and rvol_val >= 2.0:
                sell_the_news = True
                reaction_score = 0.10
                g3_detail = (
                    f"Sell-the-news rejection: stock dropped {raw_5m:.1f}% in 5m on {rvol_val:.1f}x RVOL."
                )
            elif catalyst.direction == "BULLISH" and raw_post is not None and raw_post <= -1.0:
                reaction_score = 0.25
                g3_detail = (
                    f"Negative post-news reaction ({raw_post:+.1f}%) contradicts bullish catalyst."
                )
            elif (
                catalyst.direction == "BULLISH"
                and (
                    (eff_short is not None and eff_short >= 0.25)
                    or (raw_30m is not None and raw_30m >= 0.40)
                )
                and (eff_short is None or eff_short >= 0.0)
                and (raw_30m is None or raw_30m >= 0.0)
            ):
                g3_passed = True
                # Optimal constructive breakout sits between +0.5% and +10%
                reaction_score = 0.92 if 0.5 <= move_30m <= 10.0 else 0.78
                if raw_post is not None:
                    g3_detail = (
                        f"Constructive tape confirmation (post-news {raw_post:+.1f}%, "
                        f"5m {move_5m:+.1f}%, 30m {move_30m:+.1f}%)."
                    )
                else:
                    g3_detail = (
                        f"Constructive tape confirmation (5m {move_5m:+.1f}%, 30m {move_30m:+.1f}%)."
                    )
            elif catalyst.direction == "BEARISH" and (
                (eff_short is not None and eff_short <= 0.0)
                or (raw_30m is not None and raw_30m <= 0.0)
            ):
                reaction_score = 0.85
                g3_passed = True
                g3_detail = f"Downside tape confirmation (5m {move_5m:+.1f}%, 30m {move_30m:+.1f}%)."
            else:
                reaction_score = 0.40 if catalyst.direction == "BULLISH" else 0.45
                g3_detail = (
                    f"Price reaction flat/unconfirmed (5m {move_5m:+.1f}%, 30m {move_30m:+.1f}%)."
                )

        # ------------------------------------------------------------------
        # Gate 4: Volume Confirmation
        # ------------------------------------------------------------------
        g4_passed = False
        volume_score = 0.0
        if snapshot is None:
            g4_detail = "No market volume data available."
        else:
            rvol = snapshot.rvol
            vol_5m = snapshot.vol_5m_ratio
            if (rvol is not None and rvol >= 1.5) or (vol_5m is not None and vol_5m >= 2.5):
                g4_passed = True
                effective_rvol = max(rvol or 0.0, (vol_5m or 0.0) / 1.5)
                volume_score = _clamp01(0.65 + min(0.35, (effective_rvol - 1.5) * 0.18))
                g4_detail = (
                    f"Institutional volume confirmed (RVOL {rvol:.2f}x"
                    + (f", 5m vol {vol_5m:.1f}x)." if vol_5m is not None else ").")
                    if rvol is not None
                    else f"Intraday surge confirmed (5m vol ratio {vol_5m:.1f}x)."
                )
            else:
                if rvol is not None:
                    volume_score = _clamp01(rvol / 2.2)
                    g4_detail = f"RVOL {rvol:.2f}x is below 1.50x institutional volume threshold."
                else:
                    g4_detail = "Relative volume unavailable."

        # ------------------------------------------------------------------
        # Gate 5: Liquidity & Spread Safety
        # ------------------------------------------------------------------
        illiquid_trap = False
        g5_passed = False
        liquidity_score = 0.0
        if snapshot is None or snapshot.last_price is None:
            g5_detail = "Liquidity & spread unavailable (no market snapshot)."
        else:
            price = snapshot.last_price
            adv_dollar = snapshot.avg_daily_dollar_volume_20d or 0.0
            spread = snapshot.bid_ask_spread_pct
            spread_limit = 0.75 if snapshot.market_session == "regular" else 1.50

            if price < 1.50 or adv_dollar < 2_000_000 or (spread is not None and spread > 2.0):
                illiquid_trap = True
                liquidity_score = 0.12
                g5_detail = (
                    f"Illiquid trap: price ${price:.2f}, 20d $vol ${adv_dollar:,.0f}, "
                    f"spread {f'{spread:.2f}%' if spread is not None else 'n/a'}."
                )
            elif spread is None:
                # Free OHLCV feeds omit L1 NBBO bid/ask quotes: require higher institutional tier!
                if price >= 5.00 and adv_dollar >= 20_000_000:
                    g5_passed = True
                    liquidity_score = 0.85
                    g5_detail = (
                        f"Liquid ${adv_dollar:,.0f} 20d $vol tier (${price:.2f}); "
                        "L1 bid/ask quote unavailable on free feed."
                    )
                else:
                    liquidity_score = 0.45
                    g5_detail = (
                        f"L1 bid/ask spread unavailable on free feed and liquidity "
                        f"(${price:.2f}, ${adv_dollar:,.0f} 20d $vol) below $5 / $20M tier."
                    )
            else:
                spread_ok = spread <= spread_limit
                price_ok = price >= 2.00
                adv_ok = adv_dollar >= 5_000_000
                g5_passed = price_ok and adv_ok and spread_ok
                if g5_passed:
                    liquidity_score = 0.96 if spread <= 0.15 else 0.84
                    g5_detail = (
                        f"Liquid tape: ${price:.2f}, 20d $vol ${adv_dollar:,.0f}, "
                        f"spread {spread:.3f}%."
                    )
                else:
                    liquidity_score = 0.45
                    g5_detail = (
                        f"Below institutional liquidity bar: ${price:.2f}, "
                        f"20d $vol ${adv_dollar:,.0f}, "
                        f"spread {spread:.2f}% (limit {spread_limit:.2f}%)."
                    )

        # ------------------------------------------------------------------
        # Gate 6: Risk & Dilution Guard
        # ------------------------------------------------------------------
        active_conflicts = [
            r.strip() for r in (conflicting_bearish_reasons or []) if r and r.strip()
        ]
        has_bullish_conflict = catalyst.direction == "BULLISH" and bool(active_conflicts)
        _severe_conflict_tokens = (
            "dilution",
            "regulatory",
            "going-concern",
            "going_concern",
            "offering",
            "sec_legal",
            "fda_crl",
        )
        has_severe_conflict = has_bullish_conflict and any(
            any(tok in reason.lower() for tok in _severe_conflict_tokens)
            for reason in active_conflicts
        )

        has_severe_risk = (
            catalyst.has_dilution_risk
            or catalyst.has_regulatory_risk
            or catalyst.has_going_concern_risk
            or catalyst.catalyst_type in _BEARISH_CATALYST_TYPES
        )
        g6_passed = (
            not has_severe_risk
            and catalyst.direction != "BEARISH"
            and not has_bullish_conflict
        )
        if has_severe_risk:
            risk_safety_score = 0.10
            flags = []
            if catalyst.has_dilution_risk:
                flags.append("dilution")
            if catalyst.has_regulatory_risk:
                flags.append("regulatory")
            if catalyst.has_going_concern_risk:
                flags.append("going-concern")
            if catalyst.catalyst_type in _BEARISH_CATALYST_TYPES:
                flags.append(catalyst.catalyst_type.lower())
            g6_detail = f"Risk guard triggered: {', '.join(flags)}."
        elif catalyst.direction == "BEARISH":
            risk_safety_score = 0.20
            g6_detail = "Catalyst direction is bearish."
        elif has_bullish_conflict:
            risk_safety_score = min(0.95, 0.25)
            conflict_summary = "; ".join(active_conflicts[:2])
            g6_detail = f"Conflicting 24h bearish/risk catalyst on ticker: {conflict_summary}."
        else:
            risk_safety_score = 0.95
            g6_detail = "No dilution, regulatory, or going-concern risks detected."

        # Delayed-tape honesty note (never pretend delayed data is real-time!)
        delayed_tape_block = False
        if (
            snapshot is not None
            and not snapshot.is_synthetic
            and snapshot.delay_minutes >= 15
            and snapshot.market_session in ("pre_market", "regular", "after_hours")
        ):
            delayed_tape_block = True
            g3_passed = False
            reaction_score = min(reaction_score, 0.55)
            g3_detail = (
                f"Delayed tape ({snapshot.delay_minutes}m delay): {g3_detail}"
            )
        elif snapshot is not None and snapshot.delay_minutes > 0:
            g3_detail = f"Delayed tape ({snapshot.delay_minutes}m delay): {g3_detail}"

        # ------------------------------------------------------------------
        # Composite Score (0..100)
        # ------------------------------------------------------------------
        composite = 100.0 * (
            _GATE_WEIGHTS["credibility"] * cred_score
            + _GATE_WEIGHTS["novelty"] * nov_score
            + _GATE_WEIGHTS["reaction"] * reaction_score
            + _GATE_WEIGHTS["volume"] * volume_score
            + _GATE_WEIGHTS["liquidity"] * liquidity_score
            + _GATE_WEIGHTS["risk_safety"] * risk_safety_score
        )
        composite = round(max(0.0, min(100.0, composite)), 2)

        gate_audit = {
            "credibility": GateCheckResult(
                gate="credibility",
                label="Source Credibility",
                passed=g1_passed,
                score=round(cred_score, 4),
                weight=_GATE_WEIGHTS["credibility"],
                detail=g1_detail,
            ),
            "novelty": GateCheckResult(
                gate="novelty",
                label="News Novelty",
                passed=g2_passed,
                score=round(nov_score, 4),
                weight=_GATE_WEIGHTS["novelty"],
                detail=g2_detail,
            ),
            "reaction": GateCheckResult(
                gate="reaction",
                label="Market Reaction",
                passed=g3_passed,
                score=round(reaction_score, 4),
                weight=_GATE_WEIGHTS["reaction"],
                detail=g3_detail,
            ),
            "volume": GateCheckResult(
                gate="volume",
                label="Volume Confirmation",
                passed=g4_passed,
                score=round(volume_score, 4),
                weight=_GATE_WEIGHTS["volume"],
                detail=g4_detail,
            ),
            "liquidity": GateCheckResult(
                gate="liquidity",
                label="Liquidity & Spread",
                passed=g5_passed,
                score=round(liquidity_score, 4),
                weight=_GATE_WEIGHTS["liquidity"],
                detail=g5_detail,
            ),
            "risk_safety": GateCheckResult(
                gate="risk_safety",
                label="Risk & Dilution Guard",
                passed=g6_passed,
                score=round(risk_safety_score, 4),
                weight=_GATE_WEIGHTS["risk_safety"],
                detail=g6_detail,
            ),
        }

        all_passed = all(g.passed for g in gate_audit.values())

        # ------------------------------------------------------------------
        # Deterministic Decision Matrix
        # ------------------------------------------------------------------
        is_bearish_event = (
            catalyst.direction == "BEARISH"
            or catalyst.has_dilution_risk
            or catalyst.catalyst_type in _BEARISH_CATALYST_TYPES
        )

        if is_bearish_event:
            if (
                cred_score >= 0.70
                and nov_score >= 0.60
                and catalyst.materiality_score >= 65.0
                and not illiquid_trap
            ):
                signal_type = "BEARISH"
                composite = round(
                    min(
                        99.0,
                        100.0
                        * (
                            0.30 * cred_score
                            + 0.20 * nov_score
                            + 0.30 * (catalyst.materiality_score / 100.0)
                            + 0.20 * max(reaction_score, volume_score)
                        ),
                    ),
                    2,
                )
                primary_reason = f"Verified bearish catalyst ({catalyst.catalyst_type}): {g6_detail}"
            else:
                signal_type = "AVOID"
                primary_reason = f"Elevated downside/risk warning: {g6_detail}"
        elif illiquid_trap:
            signal_type = "AVOID"
            primary_reason = g5_detail
        elif sell_the_news:
            signal_type = "AVOID"
            primary_reason = g3_detail
        elif hard_chasing_avoid:
            signal_type = "AVOID"
            primary_reason = g3_detail
        elif cred_score < 0.50 and catalyst.direction == "BULLISH":
            signal_type = "AVOID"
            primary_reason = f"Low-credibility bullish claim rejected: {g1_detail}"
        elif has_severe_conflict:
            signal_type = "AVOID"
            primary_reason = f"BUY blocked by active conflicting risk catalyst: {g6_detail}"
        elif has_bullish_conflict:
            signal_type = "WATCH"
            primary_reason = (
                f"Downgraded from BUY due to conflicting 24h bearish catalyst: {g6_detail}"
            )
        elif delayed_tape_block and catalyst.direction == "BULLISH":
            signal_type = "WATCH"
            primary_reason = (
                f"Market data is delayed by {snapshot.delay_minutes}m; downgraded from BUY "  # type: ignore[union-attr]
                "to WATCH to avoid acting on stale price tape."
            )
        elif (
            catalyst.direction == "BULLISH"
            and ticker_role == "primary"
            and catalyst.materiality_score >= 72.0
            and all_passed
            and composite >= 75.0
        ):
            signal_type = "BUY"
            primary_reason = (
                f"All 6 gates passed ({composite:.1f}/100): fresh {catalyst.catalyst_type} "
                f"confirmed by liquid tape and volume."
            )
        else:
            signal_type = "WATCH"
            failed = [g.detail for g in gate_audit.values() if not g.passed]
            if failed:
                primary_reason = failed[0]
            elif ticker_role != "primary":
                primary_reason = "Ticker is mentioned indirectly rather than as the primary catalyst."
            elif catalyst.materiality_score < 72.0:
                primary_reason = (
                    f"Materiality {catalyst.materiality_score:.0f}/100 is below 72 threshold for BUY."
                )
            else:
                primary_reason = f"Composite score {composite:.1f}/100 below 75.0 BUY bar."

        confidence_tier = (
            "HIGH"
            if composite >= 80.0 and (signal_type in ("BUY", "BEARISH"))
            else ("MEDIUM" if composite >= 55.0 else "LOW")
        )

        # Deterministic Risk Level (LOW / MODERATE / HIGH / EXTREME)
        if (
            illiquid_trap
            or catalyst.has_going_concern_risk
            or hard_chasing_avoid
            or (catalyst.has_dilution_risk and catalyst.has_regulatory_risk)
        ):
            risk_level = "EXTREME"
        elif (
            has_severe_risk
            or has_bullish_conflict
            or chasing_trap
            or sell_the_news
            or not g5_passed
            or snapshot is None
            or delayed_tape_block
        ):
            risk_level = "HIGH"
        elif all_passed and composite >= 82.0 and liquidity_score >= 0.85:
            risk_level = "LOW"
        else:
            risk_level = "MODERATE"

        # Deterministic Time Horizon based on catalyst type & urgency
        if catalyst.catalyst_type in (
            "M_AND_A_TARGET",
            "M_AND_A_ACQUIRER",
            "FDA_APPROVAL",
            "FDA_CRL_REJECTION",
        ):
            time_horizon = "EVENT_DRIVEN"
        elif catalyst.catalyst_type in (
            "DILUTION_OFFERING",
            "SEC_LEGAL_PROBE",
            "MACRO_SECTOR",
        ):
            time_horizon = "MULTI_WEEK"
        elif catalyst.catalyst_type in (
            "EARNINGS_BEAT_RAISE",
            "EARNINGS_MISS_CUT",
            "GUIDANCE_UPGRADE",
            "GUIDANCE_DOWNGRADE",
        ):
            time_horizon = "SWING_1_5D"
        else:
            time_horizon = (
                "INTRADAY"
                if catalyst.urgency_tier in ("IMMEDIATE", "HIGH")
                else "SWING_1_5D"
            )

        return SignalEvaluationResult(
            signal_type=signal_type,
            composite_score=composite,
            confidence_tier=confidence_tier,
            risk_level=risk_level,
            time_horizon=time_horizon,
            credibility_score=round(cred_score, 4),
            novelty_score=round(nov_score, 4),
            reaction_score=round(reaction_score, 4),
            volume_score=round(volume_score, 4),
            liquidity_score=round(liquidity_score, 4),
            risk_safety_score=round(risk_safety_score, 4),
            gate_passed_all=all_passed,
            gate_audit=gate_audit,
            primary_reason=primary_reason,
            advisory_only=True,
        )


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))
