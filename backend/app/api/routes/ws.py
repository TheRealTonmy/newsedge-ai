from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core.redis import PUBSUB_REALTIME_EVENTS, get_redis_client
from app.core.security import verify_ws_optional_token

logger = logging.getLogger(__name__)
router = APIRouter(tags=["websocket"])

_MAX_INBOUND_WS_BYTES = 4096


def _matches_subscription(envelope: dict[str, Any], sub: dict[str, Any]) -> bool:
    event_type = envelope.get("event", "")
    data = envelope.get("data") or {}
    is_syn = bool(data.get("is_synthetic", False))

    # Rule 4: Exclude synthetic events on live WebSocket unless explicitly opted in
    if is_syn and not sub.get("include_synthetic", False):
        return False

    tickers_filter: set[str] = sub.get("tickers", set())
    if tickers_filter:
        if event_type == "signal.created":
            if str(data.get("symbol", "")).upper() not in tickers_filter:
                return False
        elif event_type == "news.created":
            news_syms = {str(t.get("symbol", "")).upper() for t in (data.get("tickers") or [])}
            if not (news_syms & tickers_filter):
                return False

    types_filter: set[str] = sub.get("signal_types", set())
    if event_type == "signal.created" and types_filter:
        if str(data.get("signal_type", "")).upper() not in types_filter:
            return False

    return True


@router.websocket("/ws/v1/stream")
async def realtime_stream(websocket: WebSocket) -> None:
    """Real-time WebSocket stream fanned out from Redis Pub/Sub."""
    if not verify_ws_optional_token(
        websocket.headers.get("authorization"),
        websocket.query_params.get("token"),
    ):
        await websocket.close(code=1008)
        return

    await websocket.accept()
    redis = get_redis_client()
    pubsub = redis.pubsub()
    await pubsub.subscribe(PUBSUB_REALTIME_EVENTS)

    subscription: dict[str, Any] = {
        "tickers": set(),
        "signal_types": set(),
        "include_synthetic": False,
    }
    seq = 0

    await websocket.send_json(
        {
            "event": "connection.ready",
            "seq": seq,
            "ts": datetime.now(timezone.utc).isoformat(),
            "data": {"subscription": {"include_synthetic": False, "tickers": [], "signal_types": []}},
        }
    )

    async def reader() -> None:
        while True:
            raw = await websocket.receive_text()
            if len(raw) > _MAX_INBOUND_WS_BYTES:
                continue
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            action = msg.get("action")
            if action == "subscribe":
                tickers = msg.get("tickers") or []
                sig_types = msg.get("signal_types") or []
                subscription["tickers"] = {str(t).upper() for t in tickers if str(t).strip()}
                subscription["signal_types"] = {
                    str(s).upper() for s in sig_types if str(s).strip()
                }
                subscription["include_synthetic"] = bool(msg.get("include_synthetic", False))
                await websocket.send_json(
                    {
                        "event": "subscription.updated",
                        "ts": datetime.now(timezone.utc).isoformat(),
                        "data": {
                            "tickers": sorted(subscription["tickers"]),
                            "signal_types": sorted(subscription["signal_types"]),
                            "include_synthetic": subscription["include_synthetic"],
                        },
                    }
                )
            elif action == "ping":
                await websocket.send_json(
                    {"event": "pong", "ts": datetime.now(timezone.utc).isoformat()}
                )

    async def writer() -> None:
        nonlocal seq
        last_heartbeat = asyncio.get_running_loop().time()
        while True:
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.5)
            if message and message.get("type") == "message":
                raw_data = message.get("data")
                try:
                    envelope = json.loads(raw_data) if isinstance(raw_data, str) else raw_data
                except Exception:
                    envelope = None
                if isinstance(envelope, dict) and _matches_subscription(envelope, subscription):
                    seq += 1
                    envelope["seq"] = seq
                    envelope["ts"] = datetime.now(timezone.utc).isoformat()
                    await websocket.send_json(envelope)
            now_mono = asyncio.get_running_loop().time()
            if now_mono - last_heartbeat >= 25.0:
                await websocket.send_json(
                    {"event": "heartbeat", "ts": datetime.now(timezone.utc).isoformat()}
                )
                last_heartbeat = now_mono
            await asyncio.sleep(0.02)

    reader_task = asyncio.create_task(reader())
    writer_task = asyncio.create_task(writer())
    try:
        done, pending = await asyncio.wait(
            {reader_task, writer_task}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
        for task in done:
            exc = task.exception()
            if exc and not isinstance(exc, WebSocketDisconnect):
                logger.debug("WebSocket closed with: %s", exc)
    except WebSocketDisconnect:
        pass
    finally:
        reader_task.cancel()
        writer_task.cancel()
        await pubsub.unsubscribe(PUBSUB_REALTIME_EVENTS)
        await pubsub.aclose()
