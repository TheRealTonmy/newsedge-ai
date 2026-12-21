from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, Field

SYNTHETIC_DATA_LABEL = "[SYNTHETIC TEST DATA]"
_PRIMARY_LIVE_PROVIDERS = {"sec_edgar", "company_ir", "finnhub", "benzinga"}


def classify_news_freshness(
    *,
    provider: str,
    published_at: datetime,
    ingested_at: datetime,
    is_synthetic: bool,
) -> tuple[Literal["live", "delayed", "synthetic"], int]:
    """Deterministically classify news freshness and ingestion lag in seconds."""
    if is_synthetic or provider == "synthetic_fixture":
        return "synthetic", 0
    pub = published_at if published_at.tzinfo else published_at.replace(tzinfo=timezone.utc)
    ing = ingested_at if ingested_at.tzinfo else ingested_at.replace(tzinfo=timezone.utc)
    lag = max(0, int((ing - pub).total_seconds()))
    if provider in _PRIMARY_LIVE_PROVIDERS and lag <= 300:
        return "live", lag
    return "delayed", lag


class RawNewsEvent(BaseModel):
    """Normalized breaking news payload emitted by all ingestion adapters."""

    provider: str
    external_id: str
    url: Optional[str] = None
    headline: str
    teaser: Optional[str] = None
    body: Optional[str] = None
    author: Optional[str] = None
    source_name: str
    importance_rank: Optional[int] = Field(default=None, ge=1, le=5)
    provider_tickers: list[str] = Field(default_factory=list)
    published_at: datetime
    is_synthetic: bool = False
    data_source_label: Optional[str] = None
    # Optional test-only market snapshot injected strictly by synthetic replay fixtures
    synthetic_snapshot: Optional[dict] = None
    # Optional deterministic synthetic catalyst fixture metadata (only honored when is_synthetic=True)
    synthetic_catalyst_hint: Optional[dict] = None


class TickerLinkOut(BaseModel):
    symbol: str
    role: Literal["primary", "mentioned"]
    confidence: float
    extraction_method: str


class NewsArticleOut(BaseModel):
    id: str
    provider: str
    external_id: str
    url: Optional[str] = None
    headline: str
    teaser: Optional[str] = None
    author: Optional[str] = None
    source_name: str
    source_credibility_tier: int
    source_credibility_score: float
    published_at: datetime
    ingested_at: datetime
    news_freshness: Literal["live", "delayed", "synthetic"] = "live"
    ingestion_lag_seconds: int = 0
    story_cluster_id: Optional[str] = None
    cluster_article_count: int = 1
    novelty_score: float
    is_recap: bool
    is_synthetic: bool
    data_source_label: Optional[str] = None
    tickers: list[TickerLinkOut] = Field(default_factory=list)


class NewsListResponse(BaseModel):
    items: list[NewsArticleOut]
    total: int
    include_synthetic: bool
