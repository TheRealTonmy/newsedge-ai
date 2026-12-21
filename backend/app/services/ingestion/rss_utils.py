from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from typing import Any

from app.schemas.news import RawNewsEvent
from app.services.ingestion.base import parse_timestamp, strip_html

_ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}


def safe_parse_xml(raw_xml: str) -> ET.Element:
    """Parse RSS/Atom XML safely, rejecting DTD/entity declarations (XXE guard)."""
    head = raw_xml[:2000].upper()
    if "<!ENTITY" in head or "<!DOCTYPE" in head:
        raise ValueError("Rejected XML feed containing DTD/ENTITY declaration.")
    return ET.fromstring(raw_xml)


def parse_rss_items(
    raw_xml: str,
    *,
    provider: str,
    source_name: str,
    default_importance: int = 3,
) -> list[RawNewsEvent]:
    """Parse standard RSS 2.0 or Atom feed into normalized RawNewsEvent objects."""
    root = safe_parse_xml(raw_xml)
    events: list[RawNewsEvent] = []

    # RSS 2.0 <item>
    rss_items = root.findall(".//item")
    if rss_items:
        for item in rss_items:
            title = strip_html(item.findtext("title"))
            link = (item.findtext("link") or "").strip() or None
            guid = (item.findtext("guid") or link or "").strip()
            if not title:
                continue
            if not guid:
                guid = hashlib.sha256(title.encode("utf-8")).hexdigest()[:24]
            desc = strip_html(item.findtext("description"))
            pub_raw = item.findtext("pubDate") or item.findtext(
                "{http://purl.org/dc/elements/1.1/}date"
            )
            pub_dt = parse_timestamp(pub_raw)
            events.append(
                RawNewsEvent(
                    provider=provider,
                    external_id=guid[:240],
                    url=link,
                    headline=title,
                    teaser=desc[:500] if desc else None,
                    body=desc,
                    source_name=source_name,
                    importance_rank=default_importance,
                    provider_tickers=[],
                    published_at=pub_dt,
                    is_synthetic=False,
                )
            )
        return events

    # Atom <entry>
    entries = root.findall("atom:entry", _ATOM_NS) or root.findall("entry")
    for entry in entries:
        title = strip_html(
            entry.findtext("atom:title", namespaces=_ATOM_NS) or entry.findtext("title")
        )
        if not title:
            continue
        link_el = entry.find("atom:link[@rel='alternate']", _ATOM_NS)
        if link_el is None:
            link_el = entry.find("atom:link", _ATOM_NS) or entry.find("link")
        link = link_el.attrib.get("href") if link_el is not None else None
        ext_id = (
            entry.findtext("atom:id", namespaces=_ATOM_NS)
            or entry.findtext("id")
            or link
            or hashlib.sha256(title.encode("utf-8")).hexdigest()[:24]
        ).strip()
        summary = strip_html(
            entry.findtext("atom:summary", namespaces=_ATOM_NS)
            or entry.findtext("summary")
            or entry.findtext("atom:content", namespaces=_ATOM_NS)
        )
        updated_raw = (
            entry.findtext("atom:updated", namespaces=_ATOM_NS)
            or entry.findtext("updated")
            or entry.findtext("atom:published", namespaces=_ATOM_NS)
        )
        events.append(
            RawNewsEvent(
                provider=provider,
                external_id=ext_id[:240],
                url=link,
                headline=title,
                teaser=summary[:500] if summary else None,
                body=summary,
                source_name=source_name,
                importance_rank=default_importance,
                provider_tickers=[],
                published_at=parse_timestamp(updated_raw),
                is_synthetic=False,
            )
        )
    return events
