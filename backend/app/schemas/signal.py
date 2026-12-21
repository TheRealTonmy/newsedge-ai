from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

CatalystType = Literal[
    "EARNINGS_BEAT_RAISE",
    "EARNINGS_MISS_CUT",
    "GUIDANCE_UPGRADE",
    "GUIDANCE_DOWNGRADE",
    "FDA_APPROVAL",
    "FDA_CRL_REJECTION",
    "M_AND_A_TARGET",
    "M_AND_A_ACQUIRER",
    "CONTRACT_PARTNERSHIP",
    "DILUTION_OFFERING",
    "SEC_LEGAL_PROBE",
    "ANALYST_RATING",
    "MACRO_SECTOR",
    "RUMOR_UNVERIFIED",
    "RECAP_COMMENTARY",
    "OTHER",
]

CatalystDirection = Literal["BULLISH", "BEARISH", "NEUTRAL", "MIXED"]
PricedInAssessment = Literal[
    "FRESH_CATALYST", "PARTIALLY_PRICED_IN", "LIKELY_PRICED_IN", "STALE_RECAP"
]
SignalType = Literal["BUY", "WATCH", "AVOID", "BEARISH"]
ConfidenceTier = Literal["HIGH", "MEDIUM", "LOW"]
RiskLevel = Literal["LOW", "MODERATE", "HIGH", "EXTREME"]
TimeHorizon = Literal["INTRADAY", "SWING_1_5D", "MULTI_WEEK", "EVENT_DRIVEN"]
UrgencyTier = Literal["IMMEDIATE", "HIGH", "STANDARD", "LOW_RECAP"]

SCORING_METHODOLOGY_DOC = (
    "Dual Deterministic Scoring (0-100, zero invented confidence percentages): "
    "(1) 6-Gate Bullish/Neutral Composite: Source Credibility 18% + "
    "News Novelty 17% + Market Reaction/Anti-Chasing 20% + Volume/RVOL 15% + "
    "Liquidity/Spread 15% + Risk/Dilution Guard 15% (BUY requires all 6 gates passed, "
    "primary ticker role, materiality >= 72, and composite >= 75); "
    "(2) Bearish Severity Score (verified BEARISH verdicts): Source Credibility 30% + "
    "News Novelty 20% + Materiality 30% + Max(Reaction, Volume) 20% (capped at 99)."
)


class CatalystExtraction(BaseModel):
    """Strict structured output contract for Gemini (and optional AI plugins).

    AI providers MUST NOT emit BUY/SELL recommendations — only structured catalyst facts.
    """

    catalyst_type: CatalystType
    direction: CatalystDirection
    materiality_score: float = Field(ge=0.0, le=100.0)
    priced_in_assessment: PricedInAssessment
    sentiment_score: float = Field(default=0.0, ge=-1.0, le=1.0)
    is_breaking_news: bool = True
    urgency_tier: UrgencyTier = "STANDARD"
    stock_impact_score: float = Field(default=50.0, ge=0.0, le=100.0)
    is_official_announcement: bool = False
    is_market_moving: bool = True
    has_dilution_risk: bool = False
    has_regulatory_risk: bool = False
    has_going_concern_risk: bool = False
    key_facts: list[str] = Field(default_factory=list)
    risk_factors: list[str] = Field(default_factory=list)
    bullish_arguments: list[str] = Field(default_factory=list)
    bearish_arguments: list[str] = Field(default_factory=list)
    invalidation_conditions: list[str] = Field(default_factory=list)
    reasoning_summary: str
    llm_confidence: float = Field(default=0.0, ge=0.0, le=1.0)


class BatchCatalystItem(BaseModel):
    item_id: str
    analysis: CatalystExtraction


class BatchCatalystResponse(BaseModel):
    items: list[BatchCatalystItem]


class GateCheckResult(BaseModel):
    gate: str
    label: str
    passed: bool
    score: float = Field(ge=0.0, le=1.0)
    weight: float
    detail: str


class SignalEvaluationResult(BaseModel):
    signal_type: SignalType
    composite_score: float = Field(ge=0.0, le=100.0)
    confidence_tier: ConfidenceTier
    risk_level: RiskLevel
    time_horizon: TimeHorizon
    credibility_score: float
    novelty_score: float
    reaction_score: float
    volume_score: float
    liquidity_score: float
    risk_safety_score: float
    gate_passed_all: bool
    gate_audit: dict[str, GateCheckResult]
    primary_reason: str
    scoring_methodology: str = SCORING_METHODOLOGY_DOC
    advisory_only: bool = True


class TradingSignalOut(BaseModel):
    id: str
    article_id: str
    catalyst_id: str
    market_snapshot_id: Optional[str] = None
    symbol: str
    company_name: Optional[str] = None
    headline: str
    source_name: str
    source_url: Optional[str] = None
    ai_provider_model: Optional[str] = None
    signal_type: SignalType
    composite_score: float
    confidence_tier: ConfidenceTier
    risk_level: RiskLevel = "MODERATE"
    time_horizon: TimeHorizon = "SWING_1_5D"
    catalyst_type: str
    catalyst_direction: str
    priced_in_assessment: str = "FRESH_CATALYST"
    materiality_score: float
    sentiment_score: float = 0.0
    is_breaking_news: bool = True
    urgency_tier: str = "STANDARD"
    stock_impact_score: float = 50.0
    is_official_announcement: bool = False
    is_market_moving: bool = False
    credibility_score: float
    novelty_score: float
    reaction_score: float
    volume_score: float
    liquidity_score: float
    risk_safety_score: float
    gate_passed_all: bool
    gate_audit: dict[str, GateCheckResult]
    primary_reason: str
    reasoning_summary: str
    key_facts: list[str] = Field(default_factory=list)
    risk_factors: list[str] = Field(default_factory=list)
    bullish_arguments: list[str] = Field(default_factory=list)
    bearish_arguments: list[str] = Field(default_factory=list)
    invalidation_conditions: list[str] = Field(default_factory=list)
    scoring_methodology: str = SCORING_METHODOLOGY_DOC
    has_dilution_risk: bool = False
    has_regulatory_risk: bool = False
    has_going_concern_risk: bool = False
    last_price: Optional[float] = None
    day_change_pct: Optional[float] = None
    price_move_5m_pct: Optional[float] = None
    price_move_30m_pct: Optional[float] = None
    pre_news_price: Optional[float] = None
    post_news_price_change_pct: Optional[float] = None
    pre_news_volume_5m: Optional[int] = None
    post_news_volume_5m: Optional[int] = None
    post_news_volume_ratio: Optional[float] = None
    rvol: Optional[float] = None
    bid_ask_spread_pct: Optional[float] = None
    avg_daily_dollar_volume_20d: Optional[float] = None
    market_session: Optional[str] = None
    market_data_provider: Optional[str] = None
    data_freshness: Optional[str] = "unavailable"
    delay_minutes: int = 0
    served_from_cache: bool = False
    cache_age_seconds: int = 0
    advisory_only: bool = True
    is_synthetic: bool = False
    data_source_label: Optional[str] = None
    created_at: datetime


class SignalListResponse(BaseModel):
    items: list[TradingSignalOut]
    total: int
    include_synthetic: bool


class VerdictPerformanceStats(BaseModel):
    signal_type: SignalType
    total_count: int
    evaluated_count: int
    directional_hit_rate_pct: Optional[float] = None
    avg_return_pct: Optional[float] = None
    median_return_pct: Optional[float] = None
    avg_net_return_pct: Optional[float] = None
    net_hit_rate_pct: Optional[float] = None
    assumed_round_trip_cost_bps: float = 20.0


class SignalOutcomeRow(BaseModel):
    signal_id: str
    symbol: str
    signal_type: SignalType
    composite_score: float
    risk_level: RiskLevel
    time_horizon: TimeHorizon
    entry_price: Optional[float] = None
    latest_price: Optional[float] = None
    return_pct: Optional[float] = None
    directional_correct: Optional[bool] = None
    estimated_cost_bps: Optional[float] = None
    net_return_pct: Optional[float] = None
    net_directional_correct: Optional[bool] = None
    elapsed_minutes: Optional[int] = None
    status: Literal["evaluated", "awaiting_post_snapshot", "no_entry_price"]
    latest_data_freshness: Optional[str] = None
    is_synthetic: bool = False
    data_source_label: Optional[str] = None
    created_at: datetime


class SignalPerformanceResponse(BaseModel):
    include_synthetic: bool
    total_signals: int
    evaluated_signals: int
    min_maturity_minutes: int
    by_verdict: list[VerdictPerformanceStats]
    recent_outcomes: list[SignalOutcomeRow]
    methodology_note: str
    look_ahead_guard_enforced: bool = True
    slippage_model_note: str = ""
    advisory_only: bool = True
