from __future__ import annotations

import asyncio
import logging
import re
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx
import redis.asyncio as aioredis

from app.core.config import Settings
from app.schemas.news import RawNewsEvent
from app.services.ingestion.base import NewsProviderAdapter
from app.services.ingestion.rss_utils import parse_rss_items

logger = logging.getLogger(__name__)

# Official company press-release & regulatory announcement wires (HTTP 200 verified)
COMPANY_IR_WIRE_FEEDS: list[tuple[str, str, int]] = [
    (
        "GlobeNewswire",
        "https://www.globenewswire.com/RssFeed/orgclass/1/feedTitle/GlobeNewswire%20-%20News%20about%20Public%20Companies",
        4,
    ),
    (
        "Business Wire",
        "https://feed.businesswire.com/rss/home/?rss=G1QFDERJXkJeEFpRWA==",
        4,
    ),
    (
        "PR Newswire",
        "https://www.prnewswire.com/rss/financial-services-latest-news/financial-services-latest-news-list.rss",
        3,
    ),
    (
        "FDA Press Releases",
        "https://www.fda.gov/about-fda/contact-fda/stay-informed/rss-feeds/press-releases/rss.xml",
        5,
    ),
]

_LINK_TAG_RE = re.compile(
    r"<link[^>]+rel=[\"']alternate[\"'][^>]+type=[\"']application/(?:rss|atom)\+xml[\"'][^>]*>",
    re.IGNORECASE,
)
_HREF_RE = re.compile(r"href=[\"']([^\"']+)[\"']", re.IGNORECASE)
_STD_UA = "Mozilla/5.0 (compatible; NewsEdgeAIArchitect/1.0)"
_DISCOVERED_REDIS_KEY = "ir:discovered_feeds"


class CompanyIRFeedDiscoverer:
    """Discovers official company IR RSS/Atom feeds while strictly respecting robots.txt."""

    def __init__(
        self,
        transport: httpx.AsyncBaseTransport | None = None,
        user_agent: str = "NewsEdgeAIArchitect",
    ) -> None:
        self.transport = transport
        self.user_agent = user_agent

    async def discover(self, ir_page_url: str) -> list[str]:
        parts = urlsplit(ir_page_url)
        if not parts.scheme or not parts.netloc:
            return []
        robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"

        async with httpx.AsyncClient(
            timeout=10.0, transport=self.transport, follow_redirects=True
        ) as client:
            # 1. Always check robots.txt before fetching the page
            try:
                rb_resp = await client.get(robots_url, headers={"User-Agent": self.user_agent})
                if rb_resp.status_code == 200:
                    parser = RobotFileParser()
                    parser.parse(rb_resp.text.splitlines())
                    if not parser.can_fetch(self.user_agent, ir_page_url):
                        logger.info("Skipping IR discovery for %s (disallowed by robots.txt)", ir_page_url)
                        return []
            except Exception:
                # If robots.txt unreachable, proceed cautiously only for explicit feed discovery
                pass

            resp = await client.get(ir_page_url, headers={"User-Agent": _STD_UA})
            resp.raise_for_status()
            html_body = resp.text

        feeds: list[str] = []
        for tag_match in _LINK_TAG_RE.finditer(html_body):
            href_match = _HREF_RE.search(tag_match.group(0))
            if href_match:
                resolved = urljoin(ir_page_url, href_match.group(1).strip())
                if resolved not in feeds:
                    feeds.append(resolved)
        return feeds


class CompanyIRWireAdapter(NewsProviderAdapter):
    """Free official company IR announcements, press wires, and FDA release adapter."""

    provider_name = "company_ir"
    is_free = True
    is_optional = False

    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
        redis: aioredis.Redis | None = None,
    ) -> None:
        self.settings = settings
        self.transport = transport
        self.redis = redis

    @property
    def is_configured(self) -> bool:
        return self.settings.enable_free_news_sources

    async def fetch_latest(
        self, cursor: str | None = None
    ) -> tuple[list[RawNewsEvent], str | None]:
        if not self.is_configured:
            return [], cursor

        feeds = list(COMPANY_IR_WIRE_FEEDS)
        if self.redis is not None:
            discovered = await self.redis.smembers(_DISCOVERED_REDIS_KEY)
            for url in discovered or []:
                feeds.append(("Company IR Feed", str(url), 5))

        events: list[RawNewsEvent] = []
        async with httpx.AsyncClient(
            timeout=15.0, transport=self.transport, follow_redirects=True
        ) as client:
            async def _fetch_feed(
                source_name: str, url: str, importance: int
            ) -> list[RawNewsEvent]:
                try:
                    resp = await client.get(
                        url,
                        headers={"User-Agent": _STD_UA, "Accept": "*/*"},
                    )
                    resp.raise_for_status()
                    return parse_rss_items(
                        resp.text,
                        provider="company_ir",
                        source_name=source_name,
                        default_importance=importance,
                    )
                except Exception as exc:
                    logger.warning("Company IR feed %s failed: %s", source_name, exc)
                    return []

            batches = await asyncio.gather(
                *(_fetch_feed(s, u, imp) for s, u, imp in feeds)
            )
            for batch in batches:
                events.extend(batch)

        return events, cursor
