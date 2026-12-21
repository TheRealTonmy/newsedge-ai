from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

import httpx
import redis.asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.notification import (
    DevicePushToken,
    NotificationDelivery,
    WatchlistItem,
)
from app.models.signal import TradingSignal
from app.schemas.news import SYNTHETIC_DATA_LABEL

logger = logging.getLogger(__name__)


def _is_within_quiet_hours(start_hour: int | None, end_hour: int | None, hour_utc: int) -> bool:
    if start_hour is None or end_hour is None or start_hour == end_hour:
        return False
    if start_hour < end_hour:
        return start_hour <= hour_utc < end_hour
    # Wraps midnight (e.g., 22 -> 7)
    return hour_utc >= start_hour or hour_utc < end_hour


class PushDispatcher:
    """Expo / APNs push notification dispatcher with preference filters, cooldown & cleanup."""

    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self.transport = transport

    async def dispatch_signal(
        self,
        *,
        signal: TradingSignal,
        headline: str,
        session: AsyncSession,
        redis: aioredis.Redis,
        now_utc: datetime | None = None,
    ) -> list[NotificationDelivery]:
        ref_now = now_utc or datetime.now(timezone.utc)
        devices = (
            await session.execute(
                select(DevicePushToken).where(
                    DevicePushToken.is_active.is_(True),
                    DevicePushToken.expo_push_token.is_not(None),
                )
            )
        ).scalars().all()

        if not devices:
            return []

        deliveries: list[NotificationDelivery] = []
        messages_to_send: list[tuple[DevicePushToken, dict[str, Any], str]] = []

        for device in devices:
            # Rule 4: NEVER send synthetic test alerts to devices opted out of synthetic data
            if signal.is_synthetic and not device.include_synthetic:
                continue
            if signal.signal_type not in (device.signal_types or []):
                continue
            if signal.composite_score < device.min_signal_score:
                continue
            if _is_within_quiet_hours(
                device.quiet_hours_start, device.quiet_hours_end, ref_now.hour
            ):
                continue

            configured_tickers = {
                t.upper().strip() for t in (device.alert_tickers or []) if t and t.strip()
            }
            if configured_tickers or device.watchlist_only:
                matched_symbol = signal.symbol.upper() in configured_tickers
                if not matched_symbol and device.watchlist_only:
                    watched = await session.execute(
                        select(WatchlistItem.symbol).where(
                            WatchlistItem.device_id == device.device_id,
                            WatchlistItem.symbol == signal.symbol,
                        )
                    )
                    matched_symbol = watched.scalar_one_or_none() is not None
                if not matched_symbol:
                    continue

            cooldown_key = (
                f"notify:cooldown:{device.device_id}:{signal.symbol}:{signal.signal_type}"
            )
            if await redis.exists(cooldown_key):
                delivery = NotificationDelivery(
                    id=uuid.uuid4(),
                    signal_id=signal.id,
                    device_id=device.device_id,
                    status="suppressed_cooldown",
                )
                session.add(delivery)
                deliveries.append(delivery)
                continue

            prefix = "[SYNTHETIC TEST] " if signal.is_synthetic else ""
            title = (
                f"{prefix}{signal.signal_type} • ${signal.symbol} "
                f"({signal.composite_score:.0f}/100)"
            )
            body = headline[:160]
            payload = {
                "to": device.expo_push_token,
                "title": title,
                "body": body,
                "sound": "default",
                "priority": "high",
                "interruptionLevel": (
                    "time-sensitive"
                    if signal.signal_type in ("BUY", "BEARISH")
                    else "active"
                ),
                "data": {
                    "signalId": str(signal.id),
                    "symbol": signal.symbol,
                    "signalType": signal.signal_type,
                    "compositeScore": signal.composite_score,
                    "isSynthetic": signal.is_synthetic,
                    "dataSourceLabel": (
                        SYNTHETIC_DATA_LABEL if signal.is_synthetic else None
                    ),
                    "advisoryOnly": True,
                },
            }
            messages_to_send.append((device, payload, cooldown_key))

        if not messages_to_send:
            await session.commit()
            return deliveries

        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        if self.settings.expo_access_token:
            headers["Authorization"] = f"Bearer {self.settings.expo_access_token}"

        try:
            async with httpx.AsyncClient(
                timeout=10.0, transport=self.transport
            ) as client:
                resp = await client.post(
                    self.settings.expo_push_url,
                    json=[item[1] for item in messages_to_send],
                    headers=headers,
                )
                resp.raise_for_status()
                resp_json = resp.json()
            tickets = resp_json.get("data", []) if isinstance(resp_json, dict) else []
        except Exception as exc:
            logger.warning("Expo Push delivery failed: %s", exc)
            for device, _payload, _ck in messages_to_send:
                d = NotificationDelivery(
                    id=uuid.uuid4(),
                    signal_id=signal.id,
                    device_id=device.device_id,
                    status="failed",
                    error_message=str(exc)[:500],
                )
                session.add(d)
                deliveries.append(d)
            await session.commit()
            return deliveries

        for idx, (device, _payload, cooldown_key) in enumerate(messages_to_send):
            ticket = tickets[idx] if idx < len(tickets) and isinstance(tickets[idx], dict) else {}
            ticket_status = ticket.get("status", "unknown")
            if ticket_status == "ok":
                await redis.set(cooldown_key, "1", ex=self.settings.push_cooldown_seconds)
                delivery = NotificationDelivery(
                    id=uuid.uuid4(),
                    signal_id=signal.id,
                    device_id=device.device_id,
                    status="sent",
                    provider_ticket_id=str(ticket.get("id")) if ticket.get("id") else None,
                )
            else:
                details = ticket.get("details") or {}
                error_code = details.get("error") or ticket.get("message") or "error"
                if error_code == "DeviceNotRegistered":
                    device.is_active = False
                delivery = NotificationDelivery(
                    id=uuid.uuid4(),
                    signal_id=signal.id,
                    device_id=device.device_id,
                    status="error",
                    error_message=str(error_code)[:500],
                )
            session.add(delivery)
            deliveries.append(delivery)

        await session.commit()
        return deliveries
