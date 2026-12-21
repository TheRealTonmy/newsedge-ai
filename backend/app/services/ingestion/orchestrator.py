from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from app.schemas.news import RawNewsEvent
from app.services.ingestion.base import NewsProviderAdapter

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
        # HALF_OPEN allows a single probe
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
    """Coordinates Benzinga (primary) and Finnhub (secondary/failover) polling."""

    primary: NewsProviderAdapter
    secondary: NewsProviderAdapter
    primary_breaker: ProviderCircuitBreaker = field(default_factory=ProviderCircuitBreaker)
    secondary_breaker: ProviderCircuitBreaker = field(default_factory=ProviderCircuitBreaker)
    cursors: dict[str, str | None] = field(default_factory=dict)

    async def poll_once(self) -> tuple[list[RawNewsEvent], dict[str, str]]:
        """Poll primary and secondary adapters with automatic failover tracking."""
        collected: list[RawNewsEvent] = []
        statuses: dict[str, str] = {}

        primary_failed_or_open = False
        if not self.primary.is_configured:
            statuses[self.primary.provider_name] = "unconfigured"
            primary_failed_or_open = True
        elif not self.primary_breaker.allow_request():
            statuses[self.primary.provider_name] = "circuit_open"
            primary_failed_or_open = True
        else:
            try:
                events, next_cursor = await self.primary.fetch_latest(
                    self.cursors.get(self.primary.provider_name)
                )
                self.cursors[self.primary.provider_name] = next_cursor
                self.primary_breaker.record_success()
                collected.extend(events)
                statuses[self.primary.provider_name] = f"ok:{len(events)}"
            except Exception as exc:
                self.primary_breaker.record_failure()
                primary_failed_or_open = True
                statuses[self.primary.provider_name] = (
                    f"error:{self.primary_breaker.state}"
                )
                logger.warning(
                    "Primary news provider %s failed (%s). Circuit=%s",
                    self.primary.provider_name,
                    exc,
                    self.primary_breaker.state,
                )

        # Always run secondary when configured for cross-source verification OR failover
        if not self.secondary.is_configured:
            statuses[self.secondary.provider_name] = "unconfigured"
        elif not self.secondary_breaker.allow_request():
            statuses[self.secondary.provider_name] = "circuit_open"
        else:
            try:
                events, next_cursor = await self.secondary.fetch_latest(
                    self.cursors.get(self.secondary.provider_name)
                )
                self.cursors[self.secondary.provider_name] = next_cursor
                self.secondary_breaker.record_success()
                collected.extend(events)
                role = "failover_ok" if primary_failed_or_open else "ok"
                statuses[self.secondary.provider_name] = f"{role}:{len(events)}"
            except Exception as exc:
                self.secondary_breaker.record_failure()
                statuses[self.secondary.provider_name] = (
                    f"error:{self.secondary_breaker.state}"
                )
                logger.warning(
                    "Secondary news provider %s failed (%s). Circuit=%s",
                    self.secondary.provider_name,
                    exc,
                    self.secondary_breaker.state,
                )

        return collected, statuses
