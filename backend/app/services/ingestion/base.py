from __future__ import annotations

import html
import re
from abc import ABC, abstractmethod
from datetime import datetime, timezone

from app.schemas.news import RawNewsEvent

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")


def strip_html(value: str | None) -> str | None:
    """Safely strip HTML tags and unescape entities from wire articles."""
    if not value:
        return None
    text = _HTML_TAG_RE.sub(" ", value)
    text = html.unescape(text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    return text or None


def parse_timestamp(value: str | int | float | None) -> datetime:
    """Parse ISO-8601, RFC-2822, or Unix timestamps into UTC datetime."""
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, (int, float)):
        # Handle milliseconds if huge
        ts = value / 1000.0 if value > 10_000_000_000 else float(value)
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    raw = str(value).strip()
    try:
        iso = raw.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        from email.utils import parsedate_to_datetime

        try:
            dt = parsedate_to_datetime(raw)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            return datetime.now(timezone.utc)


class NewsProviderAdapter(ABC):
    provider_name: str

    @property
    @abstractmethod
    def is_configured(self) -> bool: ...

    @abstractmethod
    async def fetch_latest(self, cursor: str | None = None) -> tuple[list[RawNewsEvent], str | None]: ...
