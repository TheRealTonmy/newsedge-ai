from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest
import redis.asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.market import Ticker
from app.schemas.news import RawNewsEvent
from app.services.ingestion.benzinga import BenzingaAdapter, parse_benzinga_item
from app.services.ingestion.finnhub import FinnhubAdapter, parse_finnhub_item
from app.services.ingestion.orchestrator import IngestionOrchestrator
from app.services.processing.deduplicator import NewsDeduplicator
from app.services.processing.ticker_extractor import TickerExtractor


def test_parse_benzinga_strips_html_and_extracts_tickers() -> None:
    item = {
        "id": 10042,
        "title": "<b>NVIDIA</b> Beats Q3 Estimates",
        "teaser": "<p>Data center &amp; AI revenue surge.</p>",
        "body": "<div>Full story text for $NVDA.</div>",
        "author": "News Desk",
        "created": "2026-12-20T16:05:00Z",
        "updated": "2026-12-20T16:05:05Z",
        "url": "https://www.benzinga.com/news/10042?utm_source=test",
        "importance_rank": 5,
        "stocks": [{"name": "NVDA"}, {"name": "AMD"}],
    }
    parsed = parse_benzinga_item(item)
    assert parsed is not None
    assert parsed.provider == "benzinga"
    assert parsed.external_id == "10042"
    assert parsed.headline == "NVIDIA Beats Q3 Estimates"
    assert parsed.teaser == "Data center & AI revenue surge."
    assert parsed.provider_tickers == ["NVDA", "AMD"]
    assert parsed.importance_rank == 5
    assert parsed.is_synthetic is False


def test_parse_finnhub_item() -> None:
    item = {
        "id": 55501,
        "headline": "Eli Lilly Wins Regulatory Milestone",
        "summary": "Phase 3 trial met primary endpoint.",
        "source": "Reuters",
        "datetime": 1766246700,
        "url": "https://www.reuters.com/example-lly",
        "related": "LLY,NVO",
    }
    parsed = parse_finnhub_item(item)
    assert parsed is not None
    assert parsed.provider == "finnhub"
    assert parsed.external_id == "55501"
    assert parsed.source_name == "Reuters"
    assert parsed.provider_tickers == ["LLY", "NVO"]


@pytest.mark.asyncio
async def test_circuit_breaker_failover_to_finnhub() -> None:
    settings = Settings(
        benzinga_api_key="test-bz-key",
        finnhub_api_key="test-fh-key",
    )

    def bz_fail_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "upstream unavailable"})

    def fh_ok_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=[
                {
                    "id": 771,
                    "headline": "Microsoft Reports Cloud Growth",
                    "summary": "Azure accelerates.",
                    "source": "Reuters",
                    "datetime": int(datetime.now(timezone.utc).timestamp()),
                    "url": "https://example.com/msft-771",
                    "related": "MSFT",
                }
            ],
        )

    orchestrator = IngestionOrchestrator(
        primary=BenzingaAdapter(settings, transport=httpx.MockTransport(bz_fail_handler)),
        secondary=FinnhubAdapter(settings, transport=httpx.MockTransport(fh_ok_handler)),
    )

    # Trigger 3 consecutive failures -> circuit breaker opens
    for i in range(3):
        events, statuses = await orchestrator.poll_once()
        assert len(events) == 1
        assert events[0].provider == "finnhub"
        assert statuses["finnhub"] == "failover_ok:1"

    assert orchestrator.primary_breaker.state == "OPEN"
    # 4th poll short-circuits Benzinga immediately and uses Finnhub
    events, statuses = await orchestrator.poll_once()
    assert statuses["benzinga"] == "circuit_open"
    assert statuses["finnhub"] == "failover_ok:1"
    assert len(events) == 1


@pytest.mark.asyncio
async def test_deduplicator_exact_cluster_and_recap(
    db_session: AsyncSession, redis_client: aioredis.Redis
) -> None:
    dedup = NewsDeduplicator()
    now = datetime.now(timezone.utc)

    first = RawNewsEvent(
        provider="benzinga",
        external_id="bz-100",
        url="https://example.com/story/1?utm_source=x",
        headline="NVIDIA Reports Record Q3 Revenue Beat and Raises Guidance",
        source_name="Reuters",
        importance_rank=5,
        provider_tickers=["NVDA"],
        published_at=now,
    )
    res1 = await dedup.evaluate(first, db_session, redis_client)
    assert res1.is_exact_duplicate is False
    assert res1.is_near_duplicate is False
    assert res1.novelty_score > 0.90
    assert res1.source_credibility_tier == 1

    # Exact duplicate by URL (different tracking params)
    exact_dup = RawNewsEvent(
        provider="finnhub",
        external_id="fh-200",
        url="https://example.com/story/1?utm_medium=email",
        headline="NVIDIA Reports Record Q3 Revenue Beat and Raises Guidance",
        source_name="Reuters",
        published_at=now,
    )
    res_exact = await dedup.evaluate(exact_dup, db_session, redis_client)
    assert res_exact.is_exact_duplicate is True

    # Cross-provider syndicated near-duplicate
    near_dup = RawNewsEvent(
        provider="finnhub",
        external_id="fh-201",
        url="https://syndicate.example.com/repost-99",
        headline="BREAKING: NVIDIA Reports Record Q3 Revenue Beat and Raises Full-Year Guidance",
        source_name="Benzinga",
        published_at=now,
    )
    res_near = await dedup.evaluate(near_dup, db_session, redis_client)
    assert res_near.is_exact_duplicate is False
    assert res_near.is_near_duplicate is True
    assert res_near.story_cluster_id == res1.story_cluster_id
    assert res_near.cluster_article_count == 2
    assert res_near.novelty_score <= 0.30

    # Recap headline filter
    recap = RawNewsEvent(
        provider="benzinga",
        external_id="bz-102",
        url="https://example.com/recap-1",
        headline="Why Tesla Shares Are Moving Lower Today — Midday Movers",
        source_name="Benzinga",
        published_at=now - timedelta(minutes=2),
    )
    res_recap = await dedup.evaluate(recap, db_session, redis_client)
    assert res_recap.is_recap is True
    assert res_recap.novelty_score <= 0.25


@pytest.mark.asyncio
async def test_ticker_extractor_ambiguous_word_guard(db_session: AsyncSession) -> None:
    universe = (await db_session.execute(select(Ticker))).scalars().all()
    extractor = TickerExtractor(list(universe))

    # Ambiguous English words MUST yield ZERO false tickers
    noisy_event = RawNewsEvent(
        provider="benzinga",
        external_id="noise-1",
        headline="IT IS ON FOR ALL AI CEOS RIGHT NOW AS LOW RATES RUN",
        source_name="Benzinga",
        published_at=datetime.now(timezone.utc),
    )
    assert extractor.extract(noisy_event) == []

    # Qualified / cashtag / company name matches MUST succeed
    real_event = RawNewsEvent(
        provider="benzinga",
        external_id="real-1",
        headline="NVIDIA ($NVDA) Partners With ON Semiconductor (NASDAQ: ON) on Next-Gen Power Chips",
        source_name="Reuters",
        published_at=datetime.now(timezone.utc),
    )
    extracted = extractor.extract(real_event)
    symbols = {item.symbol for item in extracted}
    assert symbols == {"NVDA", "ON"}
    assert all(item.role == "primary" for item in extracted)
