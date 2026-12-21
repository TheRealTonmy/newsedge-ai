from __future__ import annotations

import json
import logging
from typing import Any

import redis.asyncio as aioredis
from redis.exceptions import ResponseError

from app.core.config import get_settings

logger = logging.getLogger(__name__)

# Redis Stream topology
STREAM_NEWS_RAW = "stream:news:raw"
STREAM_NEWS_DEDUPED = "stream:news:deduped"
STREAM_NEWS_ENRICHED = "stream:news:enriched"
STREAM_SIGNALS_GENERATED = "stream:signals:generated"
STREAM_DLQ = "stream:dlq"

# Consumer groups
CG_DEDUP = "cg:dedup"
CG_ENRICH = "cg:enrich"
CG_SIGNAL = "cg:signal"
CG_NOTIFY = "cg:notify"

# Real-time WebSocket Pub/Sub channel
PUBSUB_REALTIME_EVENTS = "pubsub:realtime:events"

STREAM_GROUPS: list[tuple[str, str]] = [
    (STREAM_NEWS_RAW, CG_DEDUP),
    (STREAM_NEWS_DEDUPED, CG_ENRICH),
    (STREAM_NEWS_ENRICHED, CG_SIGNAL),
    (STREAM_SIGNALS_GENERATED, CG_NOTIFY),
]

ALL_STREAMS: list[str] = [
    STREAM_NEWS_RAW,
    STREAM_NEWS_DEDUPED,
    STREAM_NEWS_ENRICHED,
    STREAM_SIGNALS_GENERATED,
    STREAM_DLQ,
]

_redis_client: aioredis.Redis | None = None
_redis_loop: Any = None


def get_redis_client() -> aioredis.Redis:
    global _redis_client, _redis_loop
    import asyncio

    try:
        current_loop = asyncio.get_running_loop()
    except RuntimeError:
        current_loop = None

    if _redis_client is None or (current_loop is not None and _redis_loop is not current_loop):
        settings = get_settings()
        _redis_client = aioredis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=5,
            socket_timeout=5,
        )
        _redis_loop = current_loop
    return _redis_client


async def close_redis_client() -> None:
    global _redis_client, _redis_loop
    if _redis_client is not None:
        await _redis_client.aclose()
        _redis_client = None
        _redis_loop = None


async def ensure_stream_groups(
    client: aioredis.Redis,
    groups: list[tuple[str, str]] | None = None,
) -> None:
    """Create Redis Streams and consumer groups idempotently."""
    target = groups if groups is not None else STREAM_GROUPS
    for stream_name, group_name in target:
        try:
            await client.xgroup_create(
                name=stream_name,
                groupname=group_name,
                id="0",
                mkstream=True,
            )
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise


async def xadd_event(
    client: aioredis.Redis,
    stream_name: str,
    payload: dict[str, Any],
    maxlen: int = 5000,
) -> str:
    """Append a JSON-encoded event onto a Redis Stream."""
    message_id = await client.xadd(
        name=stream_name,
        fields={"payload": json.dumps(payload, default=str)},
        maxlen=maxlen,
        approximate=True,
    )
    return str(message_id)


async def xreadgroup_events(
    client: aioredis.Redis,
    stream_name: str,
    group_name: str,
    consumer_name: str,
    count: int = 10,
    block_ms: int = 500,
) -> list[tuple[str, dict[str, Any]]]:
    """Read new events from a Redis Stream consumer group."""
    raw = await client.xreadgroup(
        groupname=group_name,
        consumername=consumer_name,
        streams={stream_name: ">"},
        count=count,
        block=block_ms,
    )
    results: list[tuple[str, dict[str, Any]]] = []
    if not raw:
        return results
    for _stream, entries in raw:
        for entry_id, fields in entries:
            payload_str = fields.get("payload", "{}")
            try:
                decoded = json.loads(payload_str)
            except json.JSONDecodeError:
                decoded = {"raw": payload_str}
            results.append((str(entry_id), decoded))
    return results


async def xack_event(
    client: aioredis.Redis,
    stream_name: str,
    group_name: str,
    entry_id: str,
) -> int:
    return int(await client.xack(stream_name, group_name, entry_id))


async def send_to_dlq(
    client: aioredis.Redis,
    source_stream: str,
    entry_id: str,
    payload: dict[str, Any],
    error: str,
) -> str:
    return await xadd_event(
        client,
        STREAM_DLQ,
        {
            "source_stream": source_stream,
            "entry_id": entry_id,
            "error": error[:1000],
            "payload": payload,
        },
        maxlen=10_000,
    )


async def publish_realtime_event(
    client: aioredis.Redis,
    event_type: str,
    data: dict[str, Any],
) -> int:
    envelope = json.dumps({"event": event_type, "data": data}, default=str)
    return int(await client.publish(PUBSUB_REALTIME_EVENTS, envelope))


async def get_stream_depths(client: aioredis.Redis) -> dict[str, int]:
    depths: dict[str, int] = {}
    for stream in ALL_STREAMS:
        try:
            depths[stream] = int(await client.xlen(stream))
        except Exception:
            depths[stream] = 0
    return depths
