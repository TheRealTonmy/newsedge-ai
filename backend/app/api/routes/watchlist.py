from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session
from app.core.security import validate_device_id
from app.models.market import Ticker
from app.models.notification import WatchlistItem

router = APIRouter(prefix="/watchlist", tags=["watchlist"])


@router.get("")
async def get_watchlist(
    x_device_id: Optional[str] = Header(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict]:
    device_id = validate_device_id(x_device_id)
    stmt = (
        select(WatchlistItem, Ticker)
        .join(Ticker, Ticker.symbol == WatchlistItem.symbol)
        .where(WatchlistItem.device_id == device_id)
        .order_by(WatchlistItem.symbol.asc())
    )
    rows = (await session.execute(stmt)).all()
    return [
        {
            "symbol": t.symbol,
            "company_name": t.company_name,
            "exchange": t.exchange,
            "sector": t.sector,
            "added_at": item.created_at.isoformat(),
        }
        for item, t in rows
    ]


@router.post("/{symbol}", status_code=status.HTTP_201_CREATED)
async def add_to_watchlist(
    symbol: str,
    x_device_id: Optional[str] = Header(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    device_id = validate_device_id(x_device_id)
    sym = symbol.upper().strip()
    ticker = await session.get(Ticker, sym)
    if ticker is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticker not found.")

    existing = await session.get(WatchlistItem, {"device_id": device_id, "symbol": sym})
    if existing is None:
        session.add(WatchlistItem(device_id=device_id, symbol=sym))
        await session.commit()
    return {"device_id": device_id, "symbol": sym, "status": "watching"}


@router.delete("/{symbol}")
async def remove_from_watchlist(
    symbol: str,
    x_device_id: Optional[str] = Header(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    device_id = validate_device_id(x_device_id)
    sym = symbol.upper().strip()
    await session.execute(
        delete(WatchlistItem).where(
            WatchlistItem.device_id == device_id,
            WatchlistItem.symbol == sym,
        )
    )
    await session.commit()
    return {"device_id": device_id, "symbol": sym, "status": "removed"}
