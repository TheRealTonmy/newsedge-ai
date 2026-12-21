from __future__ import annotations

import asyncio
import logging

import httpx

from app.core.config import Settings
from app.schemas.news import RawNewsEvent
from app.services.ingestion.base import NewsProviderAdapter
from app.services.ingestion.rss_utils import parse_rss_items

logger = logging.getLogger(__name__)

# Verified HTTP 200 free financial news RSS endpoints
FINANCIAL_RSS_FEEDS: list[tuple[str, str, int]] = [
    (
        "MarketWatch",
        "https://feeds.content.dowjones.io/public/rss/mw_realtimeheadlines",
        4,
    ),
    (
        "MarketWatch",
        "https://feeds.content.dowjones.io/public/rss/mw_topstories",
        4,
    ),
    (
        "CNBC",
        "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=10000664",
        4,
    ),
    (
        "CNBC Earnings",
        "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=15839135",
        5,
    ),
]
_DEFAULT_WATCHLIST = ["AAPL", "NVDA", "MSFT", "AMZN", "GOOGL", "META", "TSLA", "AMD", "LLY", "JPM"]
_STD_UA = "Mozilla/5.0 (compatible; NewsEdgeAIArchitect/1.0)"


class FinancialRssAdapter(NewsProviderAdapter):
    """Free aggregated financial news RSS adapter (zero API keys required)."""

    provider_name = "financial_rss"
    is_free = True
    is_optional = False

    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
        ticker_symbols: list[str] | None = None,
    ) -> None:
        self.settings = settings
        self.transport = transport
        self.ticker_symbols = ticker_symbols or list(_DEFAULT_WATCHLIST)

    @property
    def is_configured(self) -> bool:
        return self.settings.enable_free_news_sources

    async def fetch_latest(
        self, cursor: str | None = None
    ) -> tuple[list[RawNewsEvent], str | None]:
        if not self.is_configured:
            return [], cursor

        feeds = list(FINANCIAL_RSS_FEEDS)
        if self.ticker_symbols:
            sym_param = ",".join(s.upper() for s in self.ticker_symbols[:20])
            feeds.append(
                (
                    "Yahoo Finance RSS",
                    f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={sym_param}&region=US&lang=en-US",
                    3,
                )
            )

        events: list[RawNewsEvent] = []
        async with httpx.AsyncClient(
            timeout=15.0, transport=self.transport, follow_redirects=True
        ) as client:
            async def _fetch_feed(
                source_name: str, url: str, importance: int
            ) -> list[RawNewsEvent]:
                try:
                    resp = await client.get(
                        url, headers={"User-Agent": _STD_UA, "Accept": "*/*"}
                    )
                    resp.raise_for_status()
                    return parse_rss_items(
                        resp.text,
                        provider="financial_rss",
                        source_name=source_name,
                        default_importance=importance,
                    )
                except Exception as exc:
                    logger.warning("Financial RSS %s failed: %s", source_name, exc)
                    return []

            batches = await asyncio.gather(
                *(_fetch_feed(s, u, imp) for s, u, imp in feeds)
            )
            for batch in batches:
                events.extend(batch)

        return events, cursor
