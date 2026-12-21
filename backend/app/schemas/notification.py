from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

SignalTypeFilter = Literal["BUY", "WATCH", "AVOID", "BEARISH"]


class DeviceRegisterRequest(BaseModel):
    device_id: str = Field(min_length=4, max_length=128)
    expo_push_token: Optional[str] = Field(default=None, max_length=255)
    apns_device_token: Optional[str] = Field(default=None, max_length=255)
    ios_version: Optional[str] = Field(default=None, max_length=32)


class NotificationPreferencesUpdate(BaseModel):
    device_id: str = Field(min_length=4, max_length=128)
    min_signal_score: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    signal_types: Optional[list[SignalTypeFilter]] = None
    alert_tickers: Optional[list[str]] = None
    watchlist_only: Optional[bool] = None
    quiet_hours_start: Optional[int] = Field(default=None, ge=0, le=23)
    quiet_hours_end: Optional[int] = Field(default=None, ge=0, le=23)
    include_synthetic: Optional[bool] = None
    is_active: Optional[bool] = None


class DevicePreferencesOut(BaseModel):
    device_id: str
    expo_push_token: Optional[str] = None
    ios_version: Optional[str] = None
    min_signal_score: float
    signal_types: list[str]
    alert_tickers: list[str] = Field(default_factory=list)
    watchlist_only: bool
    quiet_hours_start: Optional[int] = None
    quiet_hours_end: Optional[int] = None
    include_synthetic: bool
    is_active: bool
    updated_at: datetime


class NotificationDeliveryOut(BaseModel):
    id: str
    signal_id: str
    device_id: str
    status: str
    provider_ticket_id: Optional[str] = None
    error_message: Optional[str] = None
    sent_at: datetime


class DiscordConfigUpdate(BaseModel):
    webhook_url: Optional[str] = Field(default=None, max_length=512)
    clear_webhook: bool = False
    enabled: Optional[bool] = None
    signal_types: Optional[list[SignalTypeFilter]] = None
    alert_tickers: Optional[list[str]] = None
    min_signal_score: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    include_synthetic: Optional[bool] = None
    cooldown_seconds: Optional[int] = Field(default=None, ge=0, le=86_400)


class DiscordDeliveryOut(BaseModel):
    id: str
    signal_id: Optional[str] = None
    symbol: str
    signal_type: str
    status: str
    error: Optional[str] = None
    sent_at: str


class DiscordConfigOut(BaseModel):
    configured: bool
    webhook_masked: Optional[str] = None
    enabled: bool
    signal_types: list[str]
    alert_tickers: list[str] = Field(default_factory=list)
    min_signal_score: float
    include_synthetic: bool
    cooldown_seconds: int
    retry_queue_depth: int = 0
    recent_deliveries: list[DiscordDeliveryOut] = Field(default_factory=list)
