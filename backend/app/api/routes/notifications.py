from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.models.notification import DevicePushToken, NotificationDelivery
from app.schemas.notification import (
    DevicePreferencesOut,
    DeviceRegisterRequest,
    NotificationDeliveryOut,
    NotificationPreferencesUpdate,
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
