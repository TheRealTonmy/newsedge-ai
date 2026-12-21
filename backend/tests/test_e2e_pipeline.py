from __future__ import annotations

import json
import httpx
import pytest
import redis.asyncio as aioredis
from asgi_lifespan import LifespanManager
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.redis import PUBSUB_REALTIME_EVENTS
from app.main import create_app
from app.services.ingestion.synthetic import build_synthetic_replay_suite
from app.services.pipeline.stream_pipeline import StreamPipeline


@pytest.mark.asyncio
async def test_e2e_redis_streams_pipeline_and_pubsub(
    db_session: AsyncSession, redis_client: aioredis.Redis
) -> None:
    settings = get_settings()
    pipeline = StreamPipeline(settings)

    # Subscribe to Redis Pub/Sub before draining to verify real-time event emission
    pubsub = redis_client.pubsub()
    await pubsub.subscribe(PUBSUB_REALTIME_EVENTS)

    fixtures = build_synthetic_replay_suite(run_id="e2e001")
    for event in fixtures:
        await pipeline.enqueue_raw_news(redis_client, event)

    summary = await pipeline.drain_all_stages(db_session, redis_client)
    assert summary["raw_processed"] == 7
    assert summary["deduped_articles"] == 7
    assert summary["signals_generated"] == 7

    # Collect emitted Pub/Sub events (initial None can be the subscribe ack frame)
    received_signals = []
    empty_reads = 0
    for _ in range(60):
        msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.1)
        if not msg:
            empty_reads += 1
            if received_signals and empty_reads >= 2:
                break
            if empty_reads >= 10:
                break
            continue
        empty_reads = 0
        env = json.loads(msg["data"])
        if env["event"] == "signal.created":
            received_signals.append(env["data"])

    await pubsub.unsubscribe(PUBSUB_REALTIME_EVENTS)
    await pubsub.aclose()

    assert len(received_signals) == 7
    by_sym_and_type = {(s["symbol"], s["signal_type"]) for s in received_signals}
    # Verify exact 6-gate classifications from synthetic replay suite
    assert ("NVDA", "BUY") in by_sym_and_type       # Tier-1 beat & raise
    assert ("NVDA", "WATCH") in by_sym_and_type     # Syndicated duplicate decayed novelty
    assert ("AAPL", "WATCH") in by_sym_and_type     # Positive headline, low RVOL
    assert ("SYNP", "AVOID") in by_sym_and_type     # Illiquid penny stock
    assert ("SMCI", "AVOID") in by_sym_and_type     # Parabolic chasing trap
    assert ("RIVN", "BEARISH") in by_sym_and_type   # Dilution offering
    assert ("MRNA", "BEARISH") in by_sym_and_type   # FDA CRL rejection

    # Every single signal MUST carry synthetic label & advisory_only=True
    for s in received_signals:
        assert s["is_synthetic"] is True
        assert s["data_source_label"] == "[SYNTHETIC TEST DATA]"
        assert s["advisory_only"] is True
        assert len(s["gate_audit"]) == 6


@pytest.mark.asyncio
async def test_rest_api_excludes_synthetic_by_default_and_supports_filters(
    db_session: AsyncSession, redis_client: aioredis.Redis
) -> None:
    app = create_app()

    async def override_db():
        yield db_session

    app.dependency_overrides[get_db_session] = override_db

    # Populate synthetic signals via the real Redis Streams pipeline
    pipeline = StreamPipeline(get_settings())
    for event in build_synthetic_replay_suite(run_id="api001"):
        await pipeline.enqueue_raw_news(redis_client, event)
    await pipeline.drain_all_stages(db_session, redis_client)

    async with LifespanManager(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            # Health check
            health = await client.get("/api/v1/health")
            assert health.status_code == 200
            h_body = health.json()
            assert h_body["postgres"] == "ok"
            assert h_body["redis"] == "ok"
            assert h_body["ios_min_version"] == "26.0"
            assert h_body["advisory_only"] is True

            # Default feed MUST EXCLUDE synthetic records!
            default_sigs = await client.get("/api/v1/signals")
            assert default_sigs.status_code == 200
            assert default_sigs.headers.get("cache-control") == "no-store"
            assert default_sigs.headers.get("x-content-type-options") == "nosniff"
            assert default_sigs.headers.get("x-frame-options") == "DENY"
            assert default_sigs.json()["total"] == 0
            assert default_sigs.json()["items"] == []

            # Opt-in include_synthetic=true reveals clearly labeled signals
            syn_sigs = await client.get("/api/v1/signals?include_synthetic=true")
            assert syn_sigs.status_code == 200
            payload = syn_sigs.json()
            assert payload["total"] == 7
            assert all(i["is_synthetic"] is True for i in payload["items"])
            assert all(i["data_source_label"] == "[SYNTHETIC TEST DATA]" for i in payload["items"])

            # Filter BUY only
            buy_sigs = await client.get(
                "/api/v1/signals?include_synthetic=true&signal_type=BUY"
            )
            assert buy_sigs.status_code == 200
            buy_items = buy_sigs.json()["items"]
            assert len(buy_items) == 1
            assert buy_items[0]["symbol"] == "NVDA"
            assert buy_items[0]["gate_passed_all"] is True

            # Signal detail endpoint
            detail = await client.get(f"/api/v1/signals/{buy_items[0]['id']}")
            assert detail.status_code == 200
            assert len(detail.json()["gate_audit"]) == 6

            # News endpoint excludes synthetic by default
            default_news = await client.get("/api/v1/news")
            assert default_news.json()["total"] == 0
            syn_news = await client.get("/api/v1/news?include_synthetic=true")
            assert syn_news.json()["total"] == 7

            # Watchlist CRUD scoped by X-Device-ID
            wl_missing = await client.get("/api/v1/watchlist")
            assert wl_missing.status_code == 400
            add_wl = await client.post(
                "/api/v1/watchlist/NVDA", headers={"X-Device-ID": "iphone-26-test"}
            )
            assert add_wl.status_code == 201
            get_wl = await client.get(
                "/api/v1/watchlist", headers={"X-Device-ID": "iphone-26-test"}
            )
            assert [row["symbol"] for row in get_wl.json()] == ["NVDA"]

            # Ticker overview
            overview = await client.get("/api/v1/tickers/NVDA/overview?include_synthetic=true")
            assert overview.status_code == 200
            assert overview.json()["latest_snapshot"]["is_synthetic"] is True
            assert len(overview.json()["signals"]) == 2

            # Delete watchlist item
            del_wl = await client.delete(
                "/api/v1/watchlist/NVDA", headers={"X-Device-ID": "iphone-26-test"}
            )
            assert del_wl.status_code == 200


def test_websocket_connection_ready_and_subscription() -> None:
    app = create_app()
    with TestClient(app) as client:
        with client.websocket_connect("/ws/v1/stream") as ws:
            ready = ws.receive_json()
            assert ready["event"] == "connection.ready"
            assert ready["data"]["subscription"]["include_synthetic"] is False

            ws.send_json(
                {
                    "action": "subscribe",
                    "tickers": ["nvda", "aapl"],
                    "signal_types": ["BUY", "BEARISH"],
                    "include_synthetic": True,
                }
            )
            updated = ws.receive_json()
            assert updated["event"] == "subscription.updated"
            assert updated["data"]["tickers"] == ["AAPL", "NVDA"]
            assert updated["data"]["include_synthetic"] is True

            ws.send_json({"action": "ping"})
            pong = ws.receive_json()
            assert pong["event"] == "pong"
