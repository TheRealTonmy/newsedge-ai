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


UrgencyTier = Literal["IMMEDIATE", "HIGH", "STANDARD", "LOW_RECAP"]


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
    reasoning_summary: str
    llm_confidence: float = Field(ge=0.0, le=1.0)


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
    credibility_score: float
    novelty_score: float
    reaction_score: float
    volume_score: float
    liquidity_score: float
    risk_safety_score: float
    gate_passed_all: bool
    gate_audit: dict[str, GateCheckResult]
    primary_reason: str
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
    catalyst_type: str
    catalyst_direction: str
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
    has_dilution_risk: bool = False
    has_regulatory_risk: bool = False
    has_going_concern_risk: bool = False
    last_price: Optional[float] = None
    day_change_pct: Optional[float] = None
    price_move_5m_pct: Optional[float] = None
    price_move_30m_pct: Optional[float] = None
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
