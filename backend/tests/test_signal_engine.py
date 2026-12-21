from __future__ import annotations

from datetime import datetime, timezone

from app.schemas.market import MarketSnapshotData
from app.schemas.signal import CatalystExtraction
from app.services.signals.signal_engine import SignalEngine


def _make_snapshot(**overrides) -> MarketSnapshotData:
    defaults = dict(
        symbol="NVDA",
        provider="synthetic_fixture",
        captured_at=datetime.now(timezone.utc),
        market_session="regular",
        last_price=148.50,
        prev_close=143.60,
        vwap=146.40,
        atr_14=4.20,
        bid_price=148.48,
        ask_price=148.52,
        bid_ask_spread_pct=0.027,
        day_volume=48_500_000,
        avg_daily_volume_20d=35_000_000,
        avg_daily_dollar_volume_20d=5_000_000_000.0,
        rvol=2.6,
        vol_5m_ratio=3.4,
        price_move_5m_pct=2.1,
        price_move_30m_pct=3.4,
        day_change_pct=3.41,
        is_synthetic=True,
        data_source_label="[SYNTHETIC TEST DATA]",
    )
    defaults.update(overrides)
    return MarketSnapshotData(**defaults)


def _make_catalyst(**overrides) -> CatalystExtraction:
    defaults = dict(
        catalyst_type="EARNINGS_BEAT_RAISE",
        direction="BULLISH",
        materiality_score=90.0,
        priced_in_assessment="FRESH_CATALYST",
        has_dilution_risk=False,
        has_regulatory_risk=False,
        has_going_concern_risk=False,
        key_facts=["Record revenue"],
        risk_factors=[],
        reasoning_summary="Strong beat and raise.",
        llm_confidence=0.92,
    )
    defaults.update(overrides)
    return CatalystExtraction(**defaults)


def test_case_a_positive_headline_alone_never_buys() -> None:
    engine = SignalEngine()
    res = engine.evaluate(
        source_credibility_score=0.95,
        source_name="Reuters",
        novelty_score=0.98,
        is_recap=False,
        catalyst=_make_catalyst(),
        snapshot=None,
    )
    assert res.signal_type == "WATCH"
    assert res.gate_passed_all is False
    assert res.gate_audit["reaction"].passed is False
    assert res.advisory_only is True


def test_case_b_positive_headline_low_volume_watches() -> None:
    engine = SignalEngine()
    res = engine.evaluate(
        source_credibility_score=0.95,
        source_name="Bloomberg",
        novelty_score=0.95,
        is_recap=False,
        catalyst=_make_catalyst(),
        snapshot=_make_snapshot(rvol=0.8, vol_5m_ratio=0.9),
    )
    assert res.signal_type == "WATCH"
    assert res.gate_audit["volume"].passed is False
    assert "RVOL" in res.primary_reason


def test_case_c_illiquid_penny_stock_avoids() -> None:
    engine = SignalEngine()
    res = engine.evaluate(
        source_credibility_score=0.80,
        source_name="PR Newswire",
        novelty_score=0.95,
        is_recap=False,
        catalyst=_make_catalyst(catalyst_type="CONTRACT_PARTNERSHIP", materiality_score=78.0),
        snapshot=_make_snapshot(
            last_price=1.10,
            avg_daily_dollar_volume_20d=250_000.0,
            bid_ask_spread_pct=1.90,
        ),
    )
    assert res.signal_type == "AVOID"
    assert res.gate_audit["liquidity"].passed is False


def test_case_d_parabolic_chasing_trap_avoids() -> None:
    engine = SignalEngine()
    res = engine.evaluate(
        source_credibility_score=0.90,
        source_name="Benzinga",
        novelty_score=0.92,
        is_recap=False,
        catalyst=_make_catalyst(),
        snapshot=_make_snapshot(price_move_30m_pct=24.0, day_change_pct=28.0),
    )
    assert res.signal_type == "AVOID"
    assert res.gate_audit["reaction"].passed is False
    assert "chasing" in res.primary_reason.lower()


def test_case_e_dilution_offering_triggers_bearish() -> None:
    engine = SignalEngine()
    res = engine.evaluate(
        source_credibility_score=0.95,
        source_name="SEC Filing Wire",
        novelty_score=0.95,
        is_recap=False,
        catalyst=_make_catalyst(
            catalyst_type="DILUTION_OFFERING",
            direction="BULLISH",  # Even if headline sounded positive!
            has_dilution_risk=True,
            materiality_score=85.0,
        ),
        snapshot=_make_snapshot(price_move_5m_pct=-4.5, price_move_30m_pct=-6.0),
    )
    assert res.signal_type == "BEARISH"
    assert res.gate_audit["risk_safety"].passed is False


def test_case_f_sell_the_news_dump_avoids() -> None:
    engine = SignalEngine()
    res = engine.evaluate(
        source_credibility_score=0.95,
        source_name="Reuters",
        novelty_score=0.95,
        is_recap=False,
        catalyst=_make_catalyst(direction="BULLISH"),
        snapshot=_make_snapshot(price_move_5m_pct=-3.2, rvol=2.8),
    )
    assert res.signal_type == "AVOID"
    assert "sell-the-news" in res.primary_reason.lower()


def test_case_g_all_six_gates_pass_emits_buy() -> None:
    engine = SignalEngine()
    res = engine.evaluate(
        source_credibility_score=0.95,
        source_name="Reuters",
        novelty_score=0.96,
        is_recap=False,
        catalyst=_make_catalyst(),
        snapshot=_make_snapshot(),
        ticker_role="primary",
    )
    assert res.signal_type == "BUY"
    assert res.gate_passed_all is True
    assert res.composite_score >= 75.0
    assert res.confidence_tier == "HIGH"
    assert res.advisory_only is True
    assert len(res.gate_audit) == 6
    assert all(g.passed for g in res.gate_audit.values())


def test_case_h_fda_crl_rejection_emits_bearish() -> None:
    engine = SignalEngine()
    res = engine.evaluate(
        source_credibility_score=0.96,
        source_name="Reuters",
        novelty_score=0.97,
        is_recap=False,
        catalyst=_make_catalyst(
            catalyst_type="FDA_CRL_REJECTION",
            direction="BEARISH",
            materiality_score=95.0,
            has_regulatory_risk=True,
        ),
        snapshot=_make_snapshot(
            last_price=58.20,
            price_move_5m_pct=-9.8,
            price_move_30m_pct=-14.1,
            day_change_pct=-14.4,
            rvol=3.2,
        ),
    )
    assert res.signal_type == "BEARISH"
    assert res.confidence_tier == "HIGH"
    assert res.gate_audit["risk_safety"].passed is False


def test_low_credibility_rumor_never_buys() -> None:
    engine = SignalEngine()
    res = engine.evaluate(
        source_credibility_score=0.35,
        source_name="Anonymous Blog",
        novelty_score=0.95,
        is_recap=False,
        catalyst=_make_catalyst(catalyst_type="RUMOR_UNVERIFIED"),
        snapshot=_make_snapshot(),
    )
    assert res.signal_type == "AVOID"
    assert res.gate_audit["credibility"].passed is False
