from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from app.schemas.market import MarketSnapshotData
from app.schemas.signal import CatalystExtraction


class AIQuotaExhaustedError(RuntimeError):
    """Raised when an AI provider returns HTTP 429 / RESOURCE_EXHAUSTED."""

    def __init__(self, message: str, is_daily_exhausted: bool = False) -> None:
        super().__init__(message)
        self.is_daily_exhausted = is_daily_exhausted


class AIQuotaDeferredError(RuntimeError):
    """Raised by CatalystAnalyzer when quota guard pauses an item for later retry."""

    def __init__(self, reason: str, retry_at_epoch: float) -> None:
        super().__init__(f"AI request deferred ({reason}) until {retry_at_epoch}")
        self.reason = reason
        self.retry_at_epoch = retry_at_epoch


@dataclass
class AIAnalysisInput:
    item_id: str
    symbol: str
    headline: str
    teaser: str | None
    body: str | None
    source_name: str
    novelty_score: float
    is_recap: bool
    snapshot: MarketSnapshotData | None
    story_cluster_id: str | None = None
    is_synthetic: bool = False
    synthetic_hint: dict[str, Any] | None = None


@dataclass
class AIAnalysisOutput:
    extraction: CatalystExtraction
    model_name: str
    provider_id: str
    tokens_used: int = 0
    served_from_cache: bool = False


SYSTEM_PROMPT = """You are an institutional financial news analyst extracting structured catalyst facts for a quantitative trading signal engine.

STRICT RULES:
1. NEVER recommend BUY, SELL, or HOLD. Only extract factual catalyst attributes.
2. Classify sentiment_score from -1.0 (strongly bearish) to +1.0 (strongly bullish).
3. Classify is_breaking_news, urgency_tier (IMMEDIATE, HIGH, STANDARD, LOW_RECAP), stock_impact_score (0..100), is_official_announcement, and is_market_moving.
4. Provide balanced bullish_arguments (1-3 concise points), bearish_arguments (1-3 concise points), and concrete invalidation_conditions (1-2 specific thesis-breaking triggers such as price/volume failure, guidance cut, or offering risk).
5. Flag ANY equity dilution, secondary/public stock offering, S-3 shelf, ATM program, convertible note, or warrant overhang as has_dilution_risk=true.
6. Flag ANY SEC investigation, subpoena, FDA Complete Response Letter, clinical hold, Item 4.02 restatement, or DOJ/FTC probe as has_regulatory_risk=true.
7. Flag ANY going-concern warning, bankruptcy/Chapter 11, or debt covenant default as has_going_concern_risk=true.
8. Distinguish genuinely fresh material catalysts from recaps, previews, or unverified rumors.
9. Only rely on facts present in the article and market snapshot provided. Never invent figures or quotes.
10. Do NOT invent probability or confidence percentages; set llm_confidence to 0.0 and focus solely on verifiable factual fields.
"""


class BaseAIProvider(ABC):
    """Provider-independent abstraction for financial catalyst extraction."""

    provider_id: str
    is_free_tier: bool

    @property
    @abstractmethod
    def model_name(self) -> str: ...

    @property
    @abstractmethod
    def is_configured(self) -> bool: ...

    @abstractmethod
    async def analyze_single(self, item: AIAnalysisInput) -> AIAnalysisOutput: ...

    @abstractmethod
    async def analyze_batch(
        self, items: list[AIAnalysisInput]
    ) -> dict[str, AIAnalysisOutput]: ...
