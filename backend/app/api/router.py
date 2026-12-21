from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.routes import (
    dev_replay,
    health,
    monitoring,
    news,
    notifications,
    signals,
    tickers,
    watchlist,
)
from app.core.security import verify_optional_bearer_token

_auth_deps = [Depends(verify_optional_bearer_token)]

api_router = APIRouter(prefix="/api/v1")
# Keep /api/v1/health open for liveness probes
api_router.include_router(health.router)
api_router.include_router(monitoring.router, dependencies=_auth_deps)
api_router.include_router(signals.router, dependencies=_auth_deps)
api_router.include_router(news.router, dependencies=_auth_deps)
api_router.include_router(tickers.router, dependencies=_auth_deps)
api_router.include_router(watchlist.router, dependencies=_auth_deps)
api_router.include_router(notifications.router, dependencies=_auth_deps)
api_router.include_router(dev_replay.router, dependencies=_auth_deps)
