from __future__ import annotations

from fastapi import APIRouter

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

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(monitoring.router)
api_router.include_router(signals.router)
api_router.include_router(news.router)
api_router.include_router(tickers.router)
api_router.include_router(watchlist.router)
api_router.include_router(notifications.router)
api_router.include_router(dev_replay.router)
