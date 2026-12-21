from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest
import redis.asyncio as aioredis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db_session
from app.main import create_app
from app.schemas.news import RawNewsEvent
from app.schemas.signal import BatchCatalystItem, BatchCatalystResponse, CatalystExtraction
from app.services.ai.base import AIQuotaExhaustedError
from app.services.ai.catalyst_analyzer import CatalystAnalyzer
from app.services.ai.gemini_provider import GeminiAIProvider
from app.services.ingestion.company_ir import CompanyIRFeedDiscoverer
from app.services.ingestion.rss_utils import parse_rss_items
from app.services.ingestion.sec_edgar import (
    parse_sec_atom_feed,
    parse_sec_company_tickers,
)
from app.services.market.cnbc_client import CnbcQuoteMarketProvider
from app.services.market.router import MarketDataRouter
from app.services.market.yahoo_client import YahooFinanceMarketProvider
from app.services.pipeline.stream_pipeline import StreamPipeline
from app.services.quota.quota_manager import QuotaManager
from app.services.signals.signal_engine import SignalEngine


def _sample_extraction(
    catalyst_type: str = "EARNINGS_BEAT_RAISE",
    direction: str = "BULLISH",
    materiality: float = 90.0,
) -> CatalystExtraction:
    return CatalystExtraction(
        catalyst_type=catalyst_type,  # type: ignore[arg-type]
        direction=direction,  # type: ignore[arg-type]
        materiality_score=materiality,
        priced_in_assessment="FRESH_CATALYST",
        sentiment_score=0.88 if direction == "BULLISH" else -0.88,
        is_breaking_news=True,
        urgency_tier="HIGH",
        stock_impact_score=materiality,
        is_official_announcement=True,
        is_market_moving=True,
        has_dilution_risk=False,
        has_regulatory_risk=False,
        has_going_concern_risk=False,
        key_facts=["Verified via Gemini structured output"],
        risk_factors=[],
        reasoning_summary="Gemini structured financial catalyst analysis.",
        llm_confidence=0.92,
    )


def test_sec_edgar_cik_mapping_and_atom_parsing() -> None:
    raw_tickers = {
        "0": {"cik_str": 1045810, "ticker": "NVDA", "title": "NVIDIA CORP"},
        "1": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
    }
    cik_map = parse_sec_company_tickers(raw_tickers)
    assert cik_map["0001045810"] == ("NVDA", "NVIDIA CORP")

    atom_xml = """<?xml version="1.0" encoding="ISO-8859-1" ?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <title>8-K - NVIDIA CORP (0001045810) (Filer)</title>
        <link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/1045810/000104581026000010-index.htm"/>
        <summary type="html">&lt;b&gt;Filed:&lt;/b&gt; 2026-12-20 Item 2.02: Results of Operations and Financial Condition</summary>
        <updated>2026-12-20T21:00:00-05:00</updated>
        <id>urn:tag:sec.gov,2008:accession-number=0001045810-26-000010</id>
      </entry>
    </feed>"""

    events = parse_sec_atom_feed(atom_xml, form_type="8-K", cik_map=cik_map)
    assert len(events) == 1
    assert events[0].provider == "sec_edgar"
    assert events[0].provider_tickers == ["NVDA"]
    assert "Item 2.02" in events[0].headline
    assert events[0].is_synthetic is False


def test_rss_xxe_guard_and_parsing() -> None:
    malicious = '<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><rss><channel/></rss>'
    with pytest.raises(ValueError, match="DTD/ENTITY"):
        parse_rss_items(malicious, provider="financial_rss", source_name="Test")

    valid_rss = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><item>
      <title>Apple ($AAPL) Announces New Chip Architecture</title>
      <link>https://example.com/aapl-chip</link>
      <guid>mw-12345</guid>
      <description>Official update from Apple.</description>
      <pubDate>Mon, 21 Dec 2026 02:00:00 GMT</pubDate>
    </item></channel></rss>"""
    items = parse_rss_items(valid_rss, provider="financial_rss", source_name="MarketWatch")
    assert len(items) == 1
    assert items[0].external_id == "mw-12345"
    assert items[0].source_name == "MarketWatch"


@pytest.mark.asyncio
async def test_ir_feed_discoverer_respects_robots_txt() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            if "blocked" in request.url.host:
                return httpx.Response(200, text="User-agent: *\nDisallow: /\n")
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        return httpx.Response(
            200,
            text='<html><head><link rel="alternate" type="application/rss+xml" href="/feed/releases.rss" /></head></html>',
        )

    discoverer = CompanyIRFeedDiscoverer(transport=httpx.MockTransport(handler))
    assert await discoverer.discover("https://blocked.example.com/investors") == []
    found = await discoverer.discover("https://allowed.example.com/investors")
    assert found == ["https://allowed.example.com/feed/releases.rss"]


@pytest.mark.asyncio
async def test_market_data_router_fallback_and_freshness_distinction(
    redis_client: aioredis.Redis,
) -> None:
    # Wednesday 15:30 UTC == 10:30 EST (regular trading session)
    now_dt = datetime(2026, 12, 16, 15, 30, tzinfo=timezone.utc)
    recent_ts = int((now_dt - timedelta(seconds=20)).timestamp())

    def yahoo_rt_handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("interval") == "1d":
            return httpx.Response(
                200,
                json={
                    "chart": {
                        "result": [
                            {
                                "meta": {"symbol": "NVDA", "regularMarketPrice": 148.5, "chartPreviousClose": 143.5},
                                "indicators": {
                                    "quote": [
                                        {
                                            "high": [146.0] * 20,
                                            "low": [141.0] * 20,
                                            "close": [143.5] * 20,
                                            "volume": [40_000_000] * 20,
                                        }
                                    ]
                                },
                            }
                        ]
                    }
                },
            )
        return httpx.Response(
            200,
            json={
                "chart": {
                    "result": [
                        {
                            "meta": {
                                "symbol": "NVDA",
                                "regularMarketPrice": 148.5,
                                "chartPreviousClose": 143.5,
                                "regularMarketVolume": 18_000_000,
                                "regularMarketTime": recent_ts,
                                "exchangeDataDelayedBy": 0,
                            },
                            "timestamp": [recent_ts - (30 - i) * 60 for i in range(30)],
                            "indicators": {
                                "quote": [
                                    {
                                        "high": [145.0] * 25 + [149.0] * 5,
                                        "low": [143.0] * 25 + [146.0] * 5,
                                        "close": [144.0] * 25 + [148.5] * 5,
                                        "volume": [100_000] * 25 + [450_000] * 5,
                                    }
                                ]
                            },
                        }
                    ]
                }
            },
        )

    settings = Settings(enable_free_market_sources=True, free_market_cache_ttl_seconds=20)
    yahoo_ok = YahooFinanceMarketProvider(settings, transport=httpx.MockTransport(yahoo_rt_handler))
    router = MarketDataRouter(settings, providers=[yahoo_ok])

    snap1 = await router.fetch_ticker_snapshot("NVDA", redis=redis_client, now_utc=now_dt)
    assert snap1 is not None
    assert snap1.provider == "yahoo_finance"
    assert snap1.data_freshness == "real_time"
    assert snap1.delay_minutes == 0
    assert snap1.served_from_cache is False
    assert snap1.bid_ask_spread_pct is None  # honest omission of L1 spread

    # Second call MUST hit Redis cache and label data_freshness="cached"
    snap2 = await router.fetch_ticker_snapshot("NVDA", redis=redis_client, now_utc=now_dt + timedelta(seconds=5))
    assert snap2 is not None
    assert snap2.served_from_cache is True
    assert snap2.data_freshness == "cached"
    assert snap2.cache_age_seconds == 5

    # Test Yahoo failure -> automatic fallback to CNBC Quote JSON
    def yahoo_fail_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    def cnbc_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "FormattedQuoteResult": {
                    "FormattedQuote": [
                        {
                            "symbol": "MSFT",
                            "last": "430.25",
                            "previous_day_closing": "425.00",
                            "change_pct": "+1.24%",
                            "volume": "25,000,000",
                            "tendayavgvol": "20.0M",
                            "curmktstatus": "REG_MKT",
                            "realTime": "false",
                            "last_time": (now_dt - timedelta(minutes=15)).isoformat(),
                        }
                    ]
                }
            },
        )

    fallback_router = MarketDataRouter(
        settings,
        providers=[
            YahooFinanceMarketProvider(settings, transport=httpx.MockTransport(yahoo_fail_handler)),
            CnbcQuoteMarketProvider(settings, transport=httpx.MockTransport(cnbc_handler)),
        ],
    )
    snap_fb = await fallback_router.fetch_ticker_snapshot("MSFT", redis=redis_client, now_utc=now_dt)
    assert snap_fb is not None
    assert snap_fb.provider == "cnbc_quote"
    assert snap_fb.data_freshness == "delayed"
    assert snap_fb.delay_minutes >= 15

    # SignalEngine MUST downgrade BUY -> WATCH on 15m delayed tape!
    engine = SignalEngine()
    delayed_eval = engine.evaluate(
        source_credibility_score=0.98,
        source_name="SEC EDGAR",
        novelty_score=0.96,
        is_recap=False,
        catalyst=_sample_extraction(),
        snapshot=snap_fb.model_copy(
            update={
                "price_move_5m_pct": 1.5,
                "price_move_30m_pct": 3.0,
                "rvol": 2.4,
                "avg_daily_dollar_volume_20d": 500_000_000.0,
            }
        ),
    )
    assert delayed_eval.signal_type == "WATCH"
    assert "delayed" in delayed_eval.primary_reason.lower()


@pytest.mark.asyncio
async def test_only_gemini_key_end_to_end_and_quota_exhaustion_recovery(
    db_session: AsyncSession,
    redis_client: aioredis.Redis,
    monkeypatch,
) -> None:
    # Ensure NO paid/optional keys exist in env!
    for key in ("BENZINGA_API_KEY", "OPENAI_API_KEY", "FINNHUB_API_KEY", "MASSIVE_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-free-key")
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    get_settings.cache_clear()

    try:
        settings = Settings(
            gemini_api_key="test-gemini-free-key",
            ai_provider="gemini",
            gemini_model="gemini-3.5-flash-lite",
            gemini_rpd_limit=1,
            gemini_rpm_limit=15,
            gemini_max_batch_size=1,
        )
        assert settings.benzinga_configured is False
        assert settings.openai_configured is False
        assert settings.finnhub_configured is False
        assert settings.massive_configured is False

        call_log: list[str] = []

        async def mock_gemini_generate(
            model: str, prompt: str, _schema: dict[str, Any]
        ) -> tuple[str, int]:
            call_log.append(model)
            return _sample_extraction().model_dump_json(), 420

        gemini_provider = GeminiAIProvider(settings, generate_fn=mock_gemini_generate)
        analyzer = CatalystAnalyzer(settings, provider=gemini_provider)

        # Free Yahoo mock returning real-time liquid data
        now_dt = datetime.now(timezone.utc)

        class _StubMarket:
            async def fetch_ticker_snapshot(self, symbol: str, redis=None):
                from app.schemas.market import MarketSnapshotData

                return MarketSnapshotData(
                    symbol=symbol,
                    provider="yahoo_finance",
                    captured_at=now_dt,
                    market_session="regular",
                    last_price=148.50,
                    prev_close=143.50,
                    bid_ask_spread_pct=None,
                    avg_daily_dollar_volume_20d=500_000_000.0,
                    rvol=2.5,
                    price_move_5m_pct=1.8,
                    price_move_30m_pct=3.1,
                    day_change_pct=3.48,
                    data_freshness="real_time",
                    delay_minutes=0,
                    is_synthetic=False,
                )

        pipeline = StreamPipeline(
            settings,
            market_client=_StubMarket(),
            catalyst_analyzer=analyzer,
        )

        # Enqueue 2 distinct novel articles while gemini_rpd_limit=1
        ev1 = RawNewsEvent(
            provider="sec_edgar",
            external_id="sec-8k-test-001",
            url="https://www.sec.gov/example-1",
            headline="SEC Form 8-K: $NVDA — NVIDIA CORP Item 2.02 Results of Operations",
            source_name="SEC EDGAR",
            importance_rank=5,
            provider_tickers=["NVDA"],
            published_at=now_dt,
        )
        ev2 = RawNewsEvent(
            provider="company_ir",
            external_id="ir-test-002",
            url="https://example.com/aapl-release-2",
            headline="Apple ($AAPL) Unveils Major Enterprise Manufacturing Expansion",
            source_name="Business Wire",
            importance_rank=5,
            provider_tickers=["AAPL"],
            published_at=now_dt,
        )
        await pipeline.enqueue_raw_news(redis_client, ev1)
        await pipeline.enqueue_raw_news(redis_client, ev2)

        summary1 = await pipeline.drain_all_stages(db_session, redis_client)
        assert summary1["signals_generated"] == 1
        assert summary1["ai_deferred"] == 1
        assert len(call_log) == 1
        assert call_log[0] == "gemini-3.5-flash-lite"

        quota = QuotaManager(redis_client)
        assert await quota.get_deferred_queue_depth() == 1
        metrics = await quota.get_provider_metrics("gemini", rpm_limit=15, rpd_limit=1)
        assert metrics["rate_limit_status"] == "rpd_exhausted"
        assert metrics["rpd_remaining"] == 0

        # Simulate midnight PT quota reset -> queued item recovers automatically!
        await quota.reset_provider_quota_for_window("gemini")
        # Force score to now so pop_ready picks it up
        ready_items = await quota.pop_ready_deferred_ai_items(
            now_epoch=datetime.now(timezone.utc).timestamp() + 200_000
        )
        assert len(ready_items) == 1
        from app.core.redis import STREAM_NEWS_ENRICHED, xadd_event

        await xadd_event(redis_client, STREAM_NEWS_ENRICHED, ready_items[0])
        summary2 = await pipeline.drain_all_stages(db_session, redis_client)
        assert summary2["signals_generated"] == 1
        assert len(call_log) == 2
        assert await quota.get_deferred_queue_depth() == 0
    finally:
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_gemini_upstream_429_and_monitoring_dashboard(
    db_session: AsyncSession, redis_client: aioredis.Redis, monkeypatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("BENZINGA_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("MASSIVE_API_KEY", raising=False)
    monkeypatch.delenv("FINNHUB_API_KEY", raising=False)
    get_settings.cache_clear()

    try:
        settings = Settings(gemini_api_key="test-key", gemini_model="gemini-3.5-flash-lite")

        async def mock_429(_model: str, _prompt: str, _schema: dict[str, Any]):
            raise RuntimeError("429 RESOURCE_EXHAUSTED quota exceeded per day")

        analyzer = CatalystAnalyzer(settings, provider=GeminiAIProvider(settings, generate_fn=mock_429))
        from app.services.ai.base import AIQuotaDeferredError

        with pytest.raises(AIQuotaDeferredError) as exc_info:
            await analyzer.analyze(
                symbol="AAPL",
                headline="Apple Announces Major Product Milestone",
                teaser="Breaking announcement.",
                body="Full text.",
                source_name="Business Wire",
                novelty_score=0.95,
                is_recap=False,
                snapshot=None,
                redis=redis_client,
            )
        assert exc_info.value.reason == "rpd_exhausted"

        # Check monitoring dashboard endpoint
        app = create_app()

        async def override_db():
            yield db_session

        app.dependency_overrides[get_db_session] = override_db
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            health = await client.get("/api/v1/health")
            assert health.status_code == 200
            assert health.json()["status"] == "ok"
            assert health.json()["active_ai_provider"] == "gemini"
            assert health.json()["architecture_mode"] == "free_first"

            dash = await client.get("/api/v1/monitoring/dashboard")
            assert dash.status_code == 200
            body = dash.json()
            assert body["zero_unexpected_spend"] is True
            assert body["ai_provider"]["provider_id"] == "gemini"
            assert body["ai_provider"]["is_free_tier"] is True
            assert body["ai_provider"]["auto_paid_fallback"] is False
            assert any(p["provider_id"] == "sec_edgar" and p["configured"] for p in body["news_providers"])
            assert any(p["provider_id"] == "yahoo_finance" and p["configured"] for p in body["market_providers"])
            assert body["feature_availability"]["l1_bid_ask_spread"] is False
    finally:
        get_settings.cache_clear()
