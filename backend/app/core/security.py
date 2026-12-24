from __future__ import annotations

import hmac
import logging
import time
from typing import Optional

from fastapi import Header, HTTPException, Request, status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, Response

from app.core.config import get_settings
from app.core.redis import get_redis_client

logger = logging.getLogger(__name__)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach hardened security headers to all HTTP responses."""

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if request.url.path.startswith("/api/v1/signals") or request.url.path.startswith(
            "/api/v1/news"
        ):
            response.headers["Cache-Control"] = "no-store"
        return response


class RedisRateLimitMiddleware(BaseHTTPMiddleware):
    """Sliding-window Redis rate limiter keyed by client IP and device ID."""

    async def dispatch(self, request: Request, call_next) -> Response:
        settings = get_settings()
        if (
            request.url.path in ("/", "/api/v1/health", "/docs", "/openapi.json", "/redoc")
            or request.url.path.startswith("/ws/")
        ):
            return await call_next(request)

        limit = settings.rate_limit_requests_per_minute
        if limit <= 0:
            return await call_next(request)

        client_host = request.client.host if request.client else "unknown"
        device_id = request.headers.get("x-device-id", "")[:64]
        minute_bucket = int(time.time() // 60)
        key = f"ratelimit:{client_host}:{device_id}:{minute_bucket}"

        try:
            redis = get_redis_client()
            current = await redis.incr(key)
            if current == 1:
                await redis.expire(key, 65)
            if current > limit:
                return JSONResponse(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    content={"detail": "Rate limit exceeded. Please retry shortly."},
                    headers={"Retry-After": "60"},
                )
        except Exception as exc:
            # Fail open gracefully if Redis hiccups during rate check so monitoring stays up
            logger.warning("Rate limit check bypassed due to Redis error: %s", exc)

        return await call_next(request)


def _safe_eq(a: str, b: str) -> bool:
    """Constant-time compare that never raises on non-ASCII input."""
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


async def verify_optional_bearer_token(
    authorization: Optional[str] = Header(default=None),
) -> None:
    """Enforce Bearer token if API_AUTH_TOKEN is configured (constant-time comparison)."""
    settings = get_settings()
    if not settings.api_auth_token:
        return
    expected = f"Bearer {settings.api_auth_token}"
    if not authorization or not _safe_eq(authorization, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing Bearer token.",
        )


def verify_ws_optional_token(
    authorization: Optional[str],
    query_token: Optional[str],
) -> bool:
    """Validate optional API_AUTH_TOKEN for WebSocket via Authorization header or ?token=."""
    settings = get_settings()
    if not settings.api_auth_token:
        return True
    expected_header = f"Bearer {settings.api_auth_token}"
    if authorization and _safe_eq(authorization, expected_header):
        return True
    if query_token and _safe_eq(query_token, settings.api_auth_token):
        return True
    return False


def validate_device_id(device_id: Optional[str]) -> str:
    if not device_id or not device_id.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="X-Device-ID header is required.",
        )
    cleaned = device_id.strip()
    if len(cleaned) > 128:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="X-Device-ID exceeds maximum length (128).",
        )
    return cleaned
