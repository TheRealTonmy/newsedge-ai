from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx
import redis.asyncio as aioredis

from app.core.config import Settings
from app.schemas.news import RawNewsEvent
from app.services.ingestion.base import NewsProviderAdapter, parse_timestamp, strip_html
from app.services.ingestion.rss_utils import parse_rss_items, safe_parse_xml

logger = logging.getLogger(__name__)

_ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}
_CIK_RE = re.compile(r"\((\d{10})\)")
_ACC_RE = re.compile(r"accession-number=([0-9\-]+)")

# NOTE: SEC browse-edgar ONLY accepts count in {10, 20, 40, 80, 100}!
SEC_ATOM_FEEDS: list[tuple[str, str, int]] = [
    (
        "8-K",
        "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K&company=&dateb=&owner=include&start=0&count=40&output=atom",
        5,
    ),
    (
        "6-K",
        "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=6-K&company=&dateb=&owner=include&start=0&count=20&output=atom",
        4,
    ),
    (
        "S-3",
        "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=S-3&company=&dateb=&owner=include&start=0&count=20&output=atom",
        5,
    ),
]
SEC_PRESS_RELEASES_RSS = "https://www.sec.gov/news/pressreleases.rss"
SEC_TICKERS_JSON_URL = "https://www.sec.gov/files/company_tickers.json"

_ITEM_LABELS = {
    "1.01": "Material Definitive Agreement",
    "1.02": "Termination of Material Agreement",
    "1.03": "Bankruptcy/Receivership",
    "2.01": "Acquisition or Disposition",
    "2.02": "Earnings / Results of Operations",
    "2.03": "Direct Financial Obligation",
    "2.05": "Restructuring / Exit Costs",
    "2.06": "Material Impairments",
    "3.01": "Delisting Notice",
    "3.02": "Unregistered Equity Sales (Dilution)",
    "4.02": "Financial Statements Non-Reliance",
    "5.02": "Executive / Board Change",
    "7.01": "Reg FD Disclosure",
    "8.01": "Other Material Events",
}


def parse_sec_company_tickers(data: dict[str, Any]) -> dict[str, tuple[str, str]]:
    """Map zero-padded 10-digit CIK -> (TICKER, Company Title)."""
    mapping: dict[str, tuple[str, str]] = {}
    for entry in data.values():
        if not isinstance(entry, dict):
            continue
        cik_raw = entry.get("cik_str")
        ticker = str(entry.get("ticker") or "").strip().upper()
        title = str(entry.get("title") or "").strip()
        if cik_raw is None or not ticker:
            continue
        cik_padded = str(cik_raw).zfill(10)
        if cik_padded not in mapping:
            mapping[cik_padded] = (ticker, title)
    return mapping


def parse_sec_atom_feed(
    raw_xml: str,
    *,
    form_type: str,
    cik_map: dict[str, tuple[str, str]],
    importance: int = 5,
) -> list[RawNewsEvent]:
    root = safe_parse_xml(raw_xml)
    entries = root.findall("atom:entry", _ATOM_NS) or root.findall("entry")
    events: list[RawNewsEvent] = []

    for entry in entries:
        raw_title = strip_html(
            entry.findtext("atom:title", namespaces=_ATOM_NS) or entry.findtext("title")
        )
        if not raw_title or "(Issuer)" in raw_title:
            # Skip non-filer duplicate issuer entries where present
            continue

        cik_match = _CIK_RE.search(raw_title)
        cik = cik_match.group(1) if cik_match else None
        tickers: list[str] = []
        if cik and cik in cik_map:
            tickers.append(cik_map[cik][0])

        raw_id = (
            entry.findtext("atom:id", namespaces=_ATOM_NS) or entry.findtext("id") or ""
        ).strip()
        acc_match = _ACC_RE.search(raw_id)
        external_id = f"sec-{form_type}-{acc_match.group(1)}" if acc_match else raw_id[:200]
        if not external_id:
            continue

        link_el = entry.find("atom:link[@rel='alternate']", _ATOM_NS)
        if link_el is None:
            link_el = entry.find("atom:link", _ATOM_NS)
        link = link_el.attrib.get("href") if link_el is not None else None
        summary = strip_html(
            entry.findtext("atom:summary", namespaces=_ATOM_NS) or entry.findtext("summary")
        )
        updated_raw = (
            entry.findtext("atom:updated", namespaces=_ATOM_NS) or entry.findtext("updated")
        )

        # Highlight dilution & material item tags for downstream engine
        item_tags: list[str] = []
        if form_type == "S-3":
            item_tags.append("Shelf Registration / Potential Dilution")
        if summary:
            for code, desc in _ITEM_LABELS.items():
                if f"Item {code}" in summary:
                    item_tags.append(f"Item {code} ({desc})")

        ticker_prefix = f"${tickers[0]} — " if tickers else ""
        item_suffix = f" [{', '.join(item_tags[:2])}]" if item_tags else ""
        headline = f"SEC Form {form_type}: {ticker_prefix}{raw_title}{item_suffix}"

        events.append(
            RawNewsEvent(
                provider="sec_edgar",
                external_id=external_id,
                url=link,
                headline=headline,
                teaser=(summary or "")[:450] or None,
                body=summary,
                source_name="SEC EDGAR",
                importance_rank=importance,
                provider_tickers=tickers,
                published_at=parse_timestamp(updated_raw),
                is_synthetic=False,
            )
        )
    return events


class SecEdgarAdapter(NewsProviderAdapter):
    """Free authoritative primary regulatory filings adapter (zero API keys)."""

    provider_name = "sec_edgar"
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
        self._local_cik_map: dict[str, tuple[str, str]] = {}

    @property
    def is_configured(self) -> bool:
        return self.settings.enable_free_news_sources

    def _headers(self) -> dict[str, str]:
        return {
            "User-Agent": self.settings.sec_edgar_user_agent,
            "Accept": "*/*",
        }

    async def load_cik_map(self, client: httpx.AsyncClient) -> dict[str, tuple[str, str]]:
        if self._local_cik_map:
            return self._local_cik_map
        cache_key = "cache:sec:cik_map"
        if self.redis is not None:
            raw = await self.redis.get(cache_key)
            if raw:
                try:
                    loaded = json.loads(raw)
                    self._local_cik_map = {k: (v[0], v[1]) for k, v in loaded.items()}
                    return self._local_cik_map
                except Exception:
                    pass
        try:
            resp = await client.get(SEC_TICKERS_JSON_URL, headers=self._headers())
            resp.raise_for_status()
            parsed = parse_sec_company_tickers(resp.json())
            self._local_cik_map = parsed
            if self.redis is not None:
                await self.redis.set(cache_key, json.dumps(parsed), ex=86_400)
        except Exception as exc:
            logger.warning("SEC CIK ticker map load failed: %s", exc)
        return self._local_cik_map

    async def fetch_latest(
        self, cursor: str | None = None
    ) -> tuple[list[RawNewsEvent], str | None]:
        if not self.is_configured:
            return [], cursor

        events: list[RawNewsEvent] = []
        async with httpx.AsyncClient(timeout=15.0, transport=self.transport, follow_redirects=True) as client:
            cik_map = await self.load_cik_map(client)
            for form_type, url, importance in SEC_ATOM_FEEDS:
                try:
                    resp = await client.get(url, headers=self._headers())
                    resp.raise_for_status()
                    text = resp.content.decode("latin-1", errors="replace")
                    events.extend(
                        parse_sec_atom_feed(
                            text,
                            form_type=form_type,
                            cik_map=cik_map,
                            importance=importance,
                        )
                    )
                except Exception as exc:
                    logger.warning("SEC EDGAR %s feed failed: %s", form_type, exc)

            try:
                pr_resp = await client.get(SEC_PRESS_RELEASES_RSS, headers=self._headers())
                pr_resp.raise_for_status()
                events.extend(
                    parse_rss_items(
                        pr_resp.text,
                        provider="sec_edgar",
                        source_name="SEC Press Releases",
                        default_importance=5,
                    )
                )
            except Exception as exc:
                logger.warning("SEC press releases RSS failed: %s", exc)

        return events, cursor
