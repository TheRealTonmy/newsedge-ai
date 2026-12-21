from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Any

import httpx
import websockets

from app.core.config import Settings
from app.schemas.news import RawNewsEvent
from app.services.ingestion.base import NewsProviderAdapter, parse_timestamp, strip_html

logger = logging.getLogger(__name__)


def parse_benzinga_item(item: dict[str, Any]) -> RawNewsEvent | None:
    """Normalize a single Benzinga REST v2 or WebSocket news payload."""
    external_id = item.get("id")
    title = strip_html(item.get("title"))
    if external_id is None or not title:
        return None

    stocks_raw = item.get("stocks") or []
    tickers: list[str] = []
    for entry in stocks_raw:
        if isinstance(entry, dict) and entry.get("name"):
            tickers.append(str(entry["name"]).strip().upper())
        elif isinstance(entry, str) and entry.strip():
            tickers.append(entry.strip().upper())

    importance = item.get("importance_rank")
    importance_int: int | None = None
    if importance is not None:
        try:
            importance_int = max(1, min(5, int(importance)))
        except (TypeError, ValueError):
            importance_int = None

    published_at = parse_timestamp(item.get("created") or item.get("updated"))
    return RawNewsEvent(
        provider="benzinga",
        external_id=str(external_id),
        url=item.get("url") or None,
        headline=title,
        teaser=strip_html(item.get("teaser")),
        body=strip_html(item.get("body")),
        author=strip_html(item.get("author")),
        source_name="Benzinga",
        importance_rank=importance_int,
        provider_tickers=tickers,
        published_at=published_at,
        is_synthetic=False,
        data_source_label=None,
    )


class BenzingaAdapter(NewsProviderAdapter):
    """Primary breaking financial news adapter (Benzinga REST v2 + WebSocket v1)."""

    provider_name = "benzinga"

    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self.transport = transport

    @property
    def is_configured(self) -> bool:
        return self.settings.benzinga_configured

    async def fetch_latest(
        self, cursor: str | None = None
    ) -> tuple[list[RawNewsEvent], str | None]:
        if not self.is_configured:
            logger.debug("Benzinga adapter unconfigured (missing BENZINGA_API_KEY).")
            return [], cursor

        params: dict[str, Any] = {
            "token": self.settings.benzinga_api_key,
            "pageSize": 50,
            "displayOutput": "full",
            "sort": "updated:desc",
        }
        if cursor and cursor.isdigit():
            params["updatedSince"] = int(cursor)

        async with httpx.AsyncClient(
            timeout=15.0, transport=self.transport
        ) as client:
            response = await client.get(
                self.settings.benzinga_rest_url,
                params=params,
                headers={"Accept": "application/json"},
            )
            response.raise_for_status()
            payload = response.json()

        raw_items = payload if isinstance(payload, list) else payload.get("data", [])
        events: list[RawNewsEvent] = []
        newest_ts = int(cursor) if (cursor and cursor.isdigit()) else 0

        for item in raw_items:
            if not isinstance(item, dict):
                continue
            event = parse_benzinga_item(item)
            if event:
                events.append(event)
                item_ts = int(parse_timestamp(item.get("updated") or item.get("created")).timestamp())
                if item_ts > newest_ts:
                    newest_ts = item_ts

        next_cursor = str(newest_ts) if newest_ts > 0 else cursor
        return events, next_cursor

    async def stream_websocket(
        self,
        on_event: Callable[[RawNewsEvent], Awaitable[None]],
        stop_event: asyncio.Event,
    ) -> None:
        """Connect to Benzinga WebSocket news stream with 30s ping & exponential backoff."""
        if not self.is_configured:
            logger.info("Benzinga WebSocket skipped: BENZINGA_API_KEY not configured.")
            return

        backoff = 1.0
        ws_url = f"{self.settings.benzinga_ws_url}?token={self.settings.benzinga_api_key}"

        while not stop_event.is_set():
            try:
                async with websockets.connect(ws_url, ping_interval=None) as ws:
                    backoff = 1.0
                    last_ping = datetime.now(timezone.utc)
                    while not stop_event.is_set():
                        now = datetime.now(timezone.utc)
                        if (now - last_ping).total_seconds() >= 30:
                            await ws.send("ping")
                            last_ping = now
                        try:
                            raw_msg = await asyncio.wait_for(ws.recv(), timeout=10.0)
                        except asyncio.TimeoutError:
                            continue
                        if raw_msg in ("pong", "ping"):
                            continue
                        envelope = json.loads(raw_msg)
                        data = envelope.get("data", {})
                        content = data.get("content") if isinstance(data, dict) else None
                        if isinstance(content, dict):
                            event = parse_benzinga_item(content)
                            if event:
                                await on_event(event)
            except Exception as exc:
                logger.warning(
                    "Benzinga WebSocket disconnected (%s); reconnecting in %.1fs",
                    exc,
                    backoff,
                )
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2.0, 60.0)
