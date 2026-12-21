from __future__ import annotations

import uuid
from typing import Any, Optional

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.redis import get_redis_client
from app.models.notification import DevicePushToken, NotificationDelivery
from app.schemas.notification import (
    DevicePreferencesOut,
    DeviceRegisterRequest,
    DiscordConfigOut,
    DiscordConfigUpdate,
    DiscordDeliveryOut,
    NotificationDeliveryOut,
    NotificationPreferencesUpdate,
)
from app.services.notifications.discord_dispatcher import (
    DiscordDispatcher,
    mask_discord_webhook,
)

router = APIRouter(prefix="/notifications", tags=["notifications"])


def _serialize_device(dev: DevicePushToken) -> DevicePreferencesOut:
    return DevicePreferencesOut(
        device_id=dev.device_id,
        expo_push_token=dev.expo_push_token,
        ios_version=dev.ios_version,
        min_signal_score=dev.min_signal_score,
        signal_types=list(dev.signal_types or []),
        alert_tickers=list(dev.alert_tickers or []),
        watchlist_only=dev.watchlist_only,
        quiet_hours_start=dev.quiet_hours_start,
        quiet_hours_end=dev.quiet_hours_end,
        include_synthetic=dev.include_synthetic,
        is_active=dev.is_active,
        updated_at=dev.updated_at,
    )


async def _serialize_discord(
    dispatcher: DiscordDispatcher,
) -> DiscordConfigOut:
    redis = get_redis_client()
    cfg = await dispatcher.load_config(redis)
    depth = await dispatcher.get_retry_queue_depth(redis)
    history = await dispatcher.get_history(redis, limit=20)
    return DiscordConfigOut(
        configured=bool(cfg.webhook_url),
        webhook_masked=mask_discord_webhook(cfg.webhook_url),
        enabled=cfg.enabled,
        signal_types=cfg.signal_types,
        alert_tickers=cfg.alert_tickers,
        min_signal_score=cfg.min_signal_score,
        include_synthetic=cfg.include_synthetic,
        cooldown_seconds=cfg.cooldown_seconds,
        retry_queue_depth=depth,
        recent_deliveries=[DiscordDeliveryOut.model_validate(item) for item in history],
    )


@router.post("/devices", response_model=DevicePreferencesOut)
async def register_device(
    body: DeviceRegisterRequest,
    session: AsyncSession = Depends(get_db_session),
) -> DevicePreferencesOut:
    existing = (
        await session.execute(
            select(DevicePushToken).where(DevicePushToken.device_id == body.device_id)
        )
    ).scalar_one_or_none()
    if existing is None:
        existing = DevicePushToken(
            id=uuid.uuid4(),
            device_id=body.device_id,
            expo_push_token=body.expo_push_token,
            apns_device_token=body.apns_device_token,
            ios_version=body.ios_version,
            is_active=True,
        )
        session.add(existing)
    else:
        if body.expo_push_token is not None:
            existing.expo_push_token = body.expo_push_token
        if body.apns_device_token is not None:
            existing.apns_device_token = body.apns_device_token
        if body.ios_version is not None:
            existing.ios_version = body.ios_version
        existing.is_active = True

    await session.commit()
    await session.refresh(existing)
    return _serialize_device(existing)


@router.get("/preferences", response_model=DevicePreferencesOut)
async def get_preferences(
    x_device_id: Optional[str] = Header(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> DevicePreferencesOut:
    if not x_device_id or not x_device_id.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="X-Device-ID header is required."
        )
    device = (
        await session.execute(
            select(DevicePushToken).where(DevicePushToken.device_id == x_device_id.strip())
        )
    ).scalar_one_or_none()
    if device is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Device not registered."
        )
    return _serialize_device(device)


@router.patch("/preferences", response_model=DevicePreferencesOut)
async def update_preferences(
    body: NotificationPreferencesUpdate,
    session: AsyncSession = Depends(get_db_session),
) -> DevicePreferencesOut:
    device = (
        await session.execute(
            select(DevicePushToken).where(DevicePushToken.device_id == body.device_id)
        )
    ).scalar_one_or_none()
    if device is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Device not registered."
        )

    if body.min_signal_score is not None:
        device.min_signal_score = body.min_signal_score
    if body.signal_types is not None:
        device.signal_types = list(body.signal_types)
    if body.alert_tickers is not None:
        cleaned = sorted({t.upper().strip() for t in body.alert_tickers if t and t.strip()})
        device.alert_tickers = cleaned[:50]
    if body.watchlist_only is not None:
        device.watchlist_only = body.watchlist_only
    if body.quiet_hours_start is not None:
        device.quiet_hours_start = body.quiet_hours_start
    if body.quiet_hours_end is not None:
        device.quiet_hours_end = body.quiet_hours_end
    if body.include_synthetic is not None:
        device.include_synthetic = body.include_synthetic
    if body.is_active is not None:
        device.is_active = body.is_active

    await session.commit()
    await session.refresh(device)
    return _serialize_device(device)


@router.post("/test")
async def send_test_push(
    x_device_id: Optional[str] = Header(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Trigger a clearly labeled test push notification for the registered device."""
    if not x_device_id or not x_device_id.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="X-Device-ID header is required."
        )
    device = (
        await session.execute(
            select(DevicePushToken).where(DevicePushToken.device_id == x_device_id.strip())
        )
    ).scalar_one_or_none()
    if device is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Device not registered."
        )
    if not device.expo_push_token:
        return {
            "status": "skipped_no_apns_token",
            "detail": "Device registered without a physical iOS 26 APNs/Expo push token.",
        }

    settings = get_settings()
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    if settings.expo_access_token:
        headers["Authorization"] = f"Bearer {settings.expo_access_token}"

    payload = {
        "to": device.expo_push_token,
        "title": "[TEST ALERT] NEWSEDGE AI",
        "body": "Push notification delivery verified for your iOS 26 device.",
        "sound": "default",
        "priority": "high",
        "interruptionLevel": "active",
        "data": {"isTest": True, "advisoryOnly": True},
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(settings.expo_push_url, json=payload, headers=headers)
            resp.raise_for_status()
            resp_json = resp.json()
        data = resp_json.get("data", {}) if isinstance(resp_json, dict) else {}
        ticket = data[0] if isinstance(data, list) and data else (data if isinstance(data, dict) else {})
        ticket_status = ticket.get("status", "unknown")
        ticket_id = str(ticket.get("id")) if ticket.get("id") else None
        if ticket_status == "ok":
            return {"status": "sent", "provider_ticket_id": ticket_id}
        return {
            "status": "error",
            "detail": str(ticket.get("message") or ticket.get("details") or ticket_status)[:300],
        }
    except Exception as exc:
        return {"status": "failed", "detail": str(exc)[:300]}


@router.get("/history", response_model=list[NotificationDeliveryOut])
async def notification_history(
    x_device_id: Optional[str] = Header(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    session: AsyncSession = Depends(get_db_session),
) -> list[NotificationDeliveryOut]:
    stmt = select(NotificationDelivery)
    if x_device_id and x_device_id.strip():
        stmt = stmt.where(NotificationDelivery.device_id == x_device_id.strip())
    stmt = stmt.order_by(NotificationDelivery.sent_at.desc()).limit(limit)
    rows = (await session.execute(stmt)).scalars().all()
    return [
        NotificationDeliveryOut(
            id=str(r.id),
            signal_id=str(r.signal_id),
            device_id=r.device_id,
            status=r.status,
            provider_ticket_id=r.provider_ticket_id,
            error_message=r.error_message,
            sent_at=r.sent_at,
        )
        for r in rows
    ]


@router.get("/discord/config", response_model=DiscordConfigOut)
async def get_discord_config() -> DiscordConfigOut:
    dispatcher = DiscordDispatcher(get_settings())
    return await _serialize_discord(dispatcher)


@router.put("/discord/config", response_model=DiscordConfigOut)
async def update_discord_config(body: DiscordConfigUpdate) -> DiscordConfigOut:
    dispatcher = DiscordDispatcher(get_settings())
    redis = get_redis_client()
    try:
        await dispatcher.save_config(
            redis,
            webhook_url=body.webhook_url,
            clear_webhook=body.clear_webhook,
            enabled=body.enabled,
            signal_types=list(body.signal_types) if body.signal_types is not None else None,
            alert_tickers=body.alert_tickers,
            min_signal_score=body.min_signal_score,
            include_synthetic=body.include_synthetic,
            cooldown_seconds=body.cooldown_seconds,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    return await _serialize_discord(dispatcher)


@router.post("/discord/test")
async def test_discord_webhook() -> dict[str, Any]:
    dispatcher = DiscordDispatcher(get_settings())
    redis = get_redis_client()
    return await dispatcher.send_test_webhook(redis)
