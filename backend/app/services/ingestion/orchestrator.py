from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import redis.asyncio as aioredis

from app.schemas.news import RawNewsEvent
from app.services.ingestion.base import NewsProviderAdapter
from app.services.quota.quota_manager import QuotaManager

logger = logging.getLogger(__name__)


@dataclass
class ProviderCircuitBreaker:
    """Per-provider circuit breaker: CLOSED -> OPEN (3 fails) -> HALF_OPEN probe."""

    failure_threshold: int = 3
    recovery_timeout_seconds: int = 60
    consecutive_failures: int = 0
    state: str = "CLOSED"
    opened_at: datetime | None = None

    def allow_request(self) -> bool:
        if self.state == "CLOSED":
            return True
        if self.state == "OPEN":
            if self.opened_at and datetime.now(timezone.utc) >= self.opened_at + timedelta(
                seconds=self.recovery_timeout_seconds
            ):
                self.state = "HALF_OPEN"
                return True
            return False
        return True

    def record_success(self) -> None:
        self.consecutive_failures = 0
        self.state = "CLOSED"
        self.opened_at = None

    def record_failure(self) -> None:
        self.consecutive_failures += 1
        if self.consecutive_failures >= self.failure_threshold:
            self.state = "OPEN"
            self.opened_at = datetime.now(timezone.utc)


@dataclass
class IngestionOrchestrator:
    """Provider-independent news orchestrator with free-first defaults and failover.

    Supports both:
    - `providers=[...]` registry (free SEC EDGAR, Company IR, Financial RSS, optional Finnhub/Benzinga)
    - Legacy `(primary=..., secondary=...)` constructor signature for backwards compatibility.
    """

    providers: list[NewsProviderAdapter] = field(default_factory=list)
    primary: NewsProviderAdapter | None = None
    secondary: NewsProviderAdapter | None = None
    breakers: dict[str, ProviderCircuitBreaker] = field(default_factory=dict)
    cursors: dict[str, str | None] = field(default_factory=dict)
    redis: aioredis.Redis | None = None

    def __post_init__(self) -> None:
        if not self.providers:
            if self.primary is not None:
                self.providers.append(self.primary)
            if self.secondary is not None:
                self.providers.append(self.secondary)
        for p in self.providers:
            self.breakers.setdefault(p.provider_name, ProviderCircuitBreaker())

    @property
    def primary_breaker(self) -> ProviderCircuitBreaker:
        if self.primary is not None:
            return self.breakers[self.primary.provider_name]
        return self.breakers[self.providers[0].provider_name]

    @property
    def secondary_breaker(self) -> ProviderCircuitBreaker:
        if self.secondary is not None:
            return self.breakers[self.secondary.provider_name]
        if len(self.providers) > 1:
            return self.breakers[self.providers[1].provider_name]
        return self.primary_breaker

    async def poll_once(self) -> tuple[list[RawNewsEvent], dict[str, str]]:
        """Poll all configured providers concurrently with per-provider circuit breakers."""
        collected: list[RawNewsEvent] = []
        statuses: dict[str, str] = {}
        quota = QuotaManager(self.redis) if self.redis is not None else None

        eligible: list[tuple[int, NewsProviderAdapter, ProviderCircuitBreaker]] = []
        skipped: dict[int, tuple[str, str]] = {}

        for idx, adapter in enumerate(self.providers):
            name = adapter.provider_name
            breaker = self.breakers.setdefault(name, ProviderCircuitBreaker())
            if not adapter.is_configured:
                skipped[idx] = (name, "unconfigured")
            elif not breaker.allow_request():
                skipped[idx] = (name, "circuit_open")
            else:
                eligible.append((idx, adapter, breaker))

        async def _fetch_one(
            idx: int,
            adapter: NewsProviderAdapter,
            breaker: ProviderCircuitBreaker,
        ) -> tuple[int, NewsProviderAdapter, ProviderCircuitBreaker, list[RawNewsEvent], str | None, Exception | None]:
            name = adapter.provider_name
            try:
                events, next_cursor = await adapter.fetch_latest(self.cursors.get(name))
                return idx, adapter, breaker, events, next_cursor, None
            except Exception as exc:
                return idx, adapter, breaker, [], None, exc

        fetched = (
            await asyncio.gather(*(_fetch_one(i, a, b) for i, a, b in eligible))
            if eligible
            else []
        )
        fetched_by_idx = {row[0]: row for row in fetched}

        prior_failed = False
        for idx, adapter in enumerate(self.providers):
            if idx in skipped:
                name, skip_status = skipped[idx]
                statuses[name] = skip_status
                if idx == 0:
                    prior_failed = True
                continue

            _, adapter, breaker, events, next_cursor, err = fetched_by_idx[idx]
            name = adapter.provider_name
            if err is None:
                self.cursors[name] = next_cursor
                breaker.record_success()
                collected.extend(events)
                prefix = "failover_ok" if (idx > 0 and prior_failed) else "ok"
                statuses[name] = f"{prefix}:{len(events)}"
                if quota is not None:
                    await quota.record_provider_event(
                        f"news:{name}", ok=True, items_fetched=len(events)
                    )
            else:
                breaker.record_failure()
                if idx == 0:
                    prior_failed = True
                statuses[name] = f"error:{breaker.state}"
                logger.warning(
                    "News provider %s failed (%s). Circuit=%s", name, err, breaker.state
                )
                if quota is not None:
                    await quota.record_provider_event(
                        f"news:{name}", ok=False, error=str(err)
                    )

        return collected, statuses
