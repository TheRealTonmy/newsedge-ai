from __future__ import annotations

import logging
from datetime import datetime, timezone

import redis.asyncio as aioredis

from app.core.config import Settings
from app.schemas.market import MarketSnapshotData
from app.services.market.base import BaseMarketDataProvider
from app.services.market.cnbc_client import CnbcQuoteMarketProvider
from app.services.market.finnhub_quote import FinnhubMarketProvider
from app.services.market.massive_client import MassiveMarketDataClient
from app.services.market.yahoo_client import YahooFinanceMarketProvider
from app.services.quota.quota_manager import QuotaManager

logger = logging.getLogger(__name__)


class MarketDataRouter:
    """Provider-independent market data router with Redis caching & automatic fallback.

    Default priority order:
    1. Massive (optional — only when MASSIVE_API_KEY configured)
    2. Yahoo Finance Chart v8 (free, zero API key)
    3. CNBC Quote JSON (free secondary fallback)
    4. Finnhub Quote (optional — only when FINNHUB_API_KEY configured)

    Strictly labels every cached response `data_freshness="cached"` and `served_from_cache=True`.
    """

    def __init__(
        self,
        settings: Settings,
        providers: list[BaseMarketDataProvider] | None = None,
    ) -> None:
        self.settings = settings
        if providers is not None:
            self.providers = providers
        else:
            self.providers = [
                MassiveMarketDataClient(settings),  # type: ignore[list-item]
                YahooFinanceMarketProvider(settings),
                CnbcQuoteMarketProvider(settings),
                FinnhubMarketProvider(settings),
            ]

    async def fetch_ticker_snapshot(
        self,
        symbol: str,
        redis: aioredis.Redis | None = None,
        now_utc: datetime | None = None,
        reference_time: datetime | None = None,
    ) -> MarketSnapshotData | None:
        sym = symbol.upper().strip()
        ref_now = now_utc or datetime.now(timezone.utc)
        cache_key = f"cache:market:snapshot:{sym}"
        quota = QuotaManager(redis) if redis is not None else None

        # 1. Check shared Redis cache first (marks cached honestly!)
        if redis is not None:
            cached_raw = await redis.get(cache_key)
            if cached_raw:
                try:
                    cached_snap = MarketSnapshotData.model_validate_json(cached_raw)
                    age_s = max(0, int((ref_now - cached_snap.captured_at).total_seconds()))
                    cached_snap.served_from_cache = True
                    cached_snap.cache_age_seconds = age_s
                    cached_snap.data_freshness = "cached"
                    if quota is not None:
                        await quota.record_cache_hit(f"market:{cached_snap.provider}")
                    return cached_snap
                except Exception:
                    pass

        # 2. Try configured providers in priority order
        for provider in self.providers:
            if not provider.is_configured:
                continue
            prov_id = getattr(provider, "provider_id", "massive")
            try:
                snap = await provider.fetch_ticker_snapshot(
                    sym, redis=None, now_utc=ref_now, reference_time=reference_time
                )
                if snap is not None:
                    if redis is not None:
                        ttl = (
                            self.settings.massive_cache_ttl_seconds
                            if prov_id == "massive"
                            else self.settings.free_market_cache_ttl_seconds
                        )
                        await redis.set(cache_key, snap.model_dump_json(), ex=ttl)
                    if quota is not None:
                        await quota.record_provider_event(
                            f"market:{prov_id}", ok=True, items_fetched=1
                        )
                    return snap
            except Exception as exc:
                logger.warning(
                    "Market provider %s failed for %s (%s); trying next fallback.",
                    prov_id,
                    sym,
                    exc,
                )
                if quota is not None:
                    await quota.record_provider_event(
                        f"market:{prov_id}", ok=False, error=str(exc)
                    )

        return None
