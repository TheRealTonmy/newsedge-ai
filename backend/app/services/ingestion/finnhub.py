from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import websockets

from app.core.config import Settings
from app.schemas.news import RawNewsEvent
from app.services.ingestion.base import NewsProviderAdapter, parse_timestamp, strip_html

logger = logging.getLogger(__name__)


def parse_finnhub_item(item: dict[str, Any]) -> RawNewsEvent | None:
    """Normalize a single Finnhub REST market-news / company-news item."""
    external_id = item.get("id")
    headline = strip_html(item.get("headline"))
    if external_id is None or not headline:
        return None

    related = item.get("related") or ""
    tickers = [
        part.strip().upper()
        for part in str(related).split(",")
        if part.strip()
    ]
    source_name = strip_html(item.get("source")) or "Finnhub"
    published_at = parse_timestamp(item.get("datetime"))

    return RawNewsEvent(
        provider="finnhub",
        external_id=str(external_id),
        url=item.get("url") or None,
        headline=headline,
        teaser=strip_html(item.get("summary")),
        body=strip_html(item.get("summary")),
        author=None,
        source_name=source_name,
        importance_rank=None,
        provider_tickers=tickers,
        published_at=published_at,
        is_synthetic=False,
        data_source_label=None,
    )


class FinnhubAdapter(NewsProviderAdapter):
    """Secondary & failover real-time financial news adapter (Finnhub REST + WS)."""

    provider_name = "finnhub"

    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self.transport = transport

    @property
    def is_configured(self) -> bool:
        return self.settings.finnhub_configured

    async def fetch_latest(
        self, cursor: str | None = None
    ) -> tuple[list[RawNewsEvent], str | None]:
        if not self.is_configured:
            logger.debug("Finnhub adapter unconfigured (missing FINNHUB_API_KEY).")
            return [], cursor

        params: dict[str, Any] = {"category": "general"}
        if cursor and cursor.isdigit():
            params["minId"] = int(cursor)

        url = f"{self.settings.finnhub_rest_url.rstrip('/')}/news"
        async with httpx.AsyncClient(
            timeout=15.0, transport=self.transport
        ) as client:
            response = await client.get(
                url,
                params=params,
                headers={
                    "X-Finnhub-Token": self.settings.clean_finnhub_api_key or "",
                    "Accept": "application/json",
                },
            )
            response.raise_for_status()
            raw_items = response.json()

        events: list[RawNewsEvent] = []
        max_id = int(cursor) if (cursor and cursor.isdigit()) else 0
        if isinstance(raw_items, list):
            for item in raw_items:
                if not isinstance(item, dict):
                    continue
                event = parse_finnhub_item(item)
                if event:
                    events.append(event)
                    try:
                        item_id = int(item.get("id", 0))
                        if item_id > max_id:
                            max_id = item_id
                    except (TypeError, ValueError):
                        pass

        return events, str(max_id) if max_id > 0 else cursor

    async def fetch_company_news(
        self, symbol: str, lookback_days: int = 3
    ) -> list[RawNewsEvent]:
        if not self.is_configured:
            return []
        today = datetime.now(timezone.utc).date()
        start = today - timedelta(days=lookback_days)
        url = f"{self.settings.finnhub_rest_url.rstrip('/')}/company-news"
        async with httpx.AsyncClient(
            timeout=15.0, transport=self.transport
        ) as client:
            response = await client.get(
                url,
                params={
                    "symbol": symbol.upper(),
                    "from": start.isoformat(),
                    "to": today.isoformat(),
                },
                headers={"X-Finnhub-Token": self.settings.clean_finnhub_api_key or ""},
            )
            response.raise_for_status()
            raw_items = response.json()
        events: list[RawNewsEvent] = []
        if isinstance(raw_items, list):
            for item in raw_items:
                if isinstance(item, dict):
                    event = parse_finnhub_item(item)
                    if event:
                        if symbol.upper() not in event.provider_tickers:
                            event.provider_tickers.append(symbol.upper())
                        events.append(event)
        return events

    async def stream_websocket(
        self,
        symbols: list[str],
        on_event: Callable[[RawNewsEvent], Awaitable[None]],
        stop_event: asyncio.Event,
    ) -> None:
        if not self.is_configured:
            logger.info("Finnhub WebSocket skipped: FINNHUB_API_KEY not configured.")
            return
        backoff = 1.0
        ws_url = f"{self.settings.finnhub_ws_url}?token={self.settings.clean_finnhub_api_key}"
        while not stop_event.is_set():
            try:
                async with websockets.connect(ws_url) as ws:
                    backoff = 1.0
                    for sym in symbols:
                        await ws.send(json.dumps({"type": "subscribe-news", "symbol": sym}))
                    while not stop_event.is_set():
                        try:
                            raw_msg = await asyncio.wait_for(ws.recv(), timeout=15.0)
                        except asyncio.TimeoutError:
                            continue
                        payload = json.loads(raw_msg)
                        if payload.get("type") == "news":
                            for item in payload.get("data", []):
                                event = parse_finnhub_item(item)
                                if event:
                                    await on_event(event)
            except Exception as exc:
                logger.warning(
                    "Finnhub WebSocket disconnected (%s); reconnecting in %.1fs",
                    exc,
                    backoff,
                )
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2.0, 60.0)
