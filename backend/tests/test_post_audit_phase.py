"""Regression tests for Post-Audit Development Phase upgrades.

Covers:
1. Gemini-only lock (OpenAI permanently disabled) & monitoring/health telemetry.
2. Credential sanitization, non-secret key shape diagnostics & secret redaction.
3. Gemini SDK transient 503 retries, 404 free-tier-only fallback, immediate 429/auth non-retry.
4. Massive Free/Starter 403 snapshot -> delayed /v2/aggs fallback with honest delayed labeling.
5. NewsArticleOut deterministic news_freshness & ingestion_lag_seconds.
6. Production /api/v1/signals/performance synthetic isolation & observational disclaimer.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest
import redis.asyncio as aioredis
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.news import serialize_article
from app.core.config import (
    Settings,
    diagnose_gemini_key_shape,
    get_settings,
    sanitize_api_token,
    scrub_secrets,
)
from app.core.database import get_db_session
from app.main import create_app
from app.models.news import NewsArticle
from app.schemas.news import classify_news_freshness
from app.schemas.signal import CatalystExtraction
from app.services.ai.base import AIAnalysisInput, AIQuotaDeferredError, AIQuotaExhaustedError
from app.services.ai.catalyst_analyzer import CatalystAnalyzer, build_ai_provider
from app.services.ai.gemini_provider import GeminiAIProvider
from app.services.ingestion.synthetic import build_synthetic_replay_suite
from app.services.market.massive_client import MassiveMarketDataClient
from app.services.pipeline.stream_pipeline import StreamPipeline
from app.services.quota.quota_manager import QuotaManager


def _sample_extraction_json() -> str:
    return CatalystExtraction(
        catalyst_type="EARNINGS_BEAT_RAISE",
        direction="BULLISH",
        materiality_score=89.0,
        priced_in_assessment="FRESH_CATALYST",
        reasoning_summary="Verified quarterly beat and guidance raise.",
    ).model_dump_json()


def test_gemini_only_lock_ignores_openai_and_resolves_deprecated_models() -> None:
    settings = Settings(
        ai_provider="openai",
        openai_api_key="sk-ignored-openai-key",
        gemini_api_key="test-gemini-key",
        gemini_model="gemini-2.5-flash",
    )
    assert settings.openai_configured is False
    assert settings.resolved_gemini_model == "gemini-3.5-flash-lite"

    settings_37 = Settings(gemini_model="gemini-3.7-flash")
    assert settings_37.resolved_gemini_model == "gemini-3.8-flash"

    provider = build_ai_provider(settings)
    assert isinstance(provider, GeminiAIProvider)
    assert provider.provider_id == "gemini"
    assert provider.model_name == "gemini-3.5-flash-lite"


@pytest.mark.asyncio
async def test_sanitize_api_token_key_diagnostic_and_secret_redaction(
    redis_client: aioredis.Redis,
) -> None:
    # 1. Token sanitization cases
    assert sanitize_api_token(None) is None
    assert sanitize_api_token("   ") is None
    assert sanitize_api_token('  "my-secret-token"  ') == "my-secret-token"
    assert sanitize_api_token("Bearer my-secret-token") == "my-secret-token"
    assert sanitize_api_token("GEMINI_API_KEY=AIzaSyTestKey12345678901234567890123") == (
        "AIzaSyTestKey12345678901234567890123"
    )

    # Duplicated 32-char Massive token pasted twice separated by space
    token_32 = "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6"
    assert len(token_32) == 32
    assert sanitize_api_token(f"{token_32} {token_32}") == token_32
    s = Settings(massive_api_key=f"  Bearer {token_32} {token_32}  ")
    assert s.clean_massive_api_key == token_32
    assert s.massive_configured is True

    # 2. Structural key diagnostics never leak secret characters
    valid_shape = "AIza" + ("X" * 35)
    assert len(valid_shape) == 39
    diag_ok = diagnose_gemini_key_shape(valid_shape)
    assert diag_ok["configured"] is True
    assert diag_ok["matches_aiza_format"] is True
    assert diag_ok["length"] == 39
    assert valid_shape not in diag_ok["hint"]

    bad_shape = "short_non_aiza_token"
    diag_bad = diagnose_gemini_key_shape(bad_shape)
    assert diag_bad["configured"] is True
    assert diag_bad["matches_aiza_format"] is False
    assert diag_bad["length"] == len(bad_shape)
    assert bad_shape not in diag_bad["hint"]

    # 3. Secret redaction in text and Redis QuotaManager
    sec_settings = Settings(
        gemini_api_key="AIzaSecretGeminiKeyValue123456789012345",
        massive_api_key=f"{token_32} {token_32}",
    )
    leaked = (
        f"Upstream error using AIzaSecretGeminiKeyValue123456789012345 "
        f"and {token_32}"
    )
    cleaned = scrub_secrets(leaked, sec_settings)
    assert "AIzaSecretGeminiKeyValue123456789012345" not in cleaned
    assert token_32 not in cleaned
    assert "<REDACTED>" in cleaned

    # Ensure QuotaManager redacts configured env secrets before writing to Redis
    quota = QuotaManager(redis_client)
    get_settings.cache_clear()
    await quota.record_auth_error(
        "gemini",
        error=scrub_secrets(leaked, sec_settings),
    )
    metrics = await quota.get_provider_metrics("gemini")
    assert metrics["last_error"] is not None
    assert token_32 not in metrics["last_error"]
    assert "<REDACTED>" in metrics["last_error"]


@pytest.mark.asyncio
async def test_gemini_provider_transient_503_retry_404_fallback_and_non_retry_429_auth(
    redis_client: aioredis.Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Speed up retry sleeps during unit test
    async def _fast_sleep(_delay: float) -> None:
        return None

    monkeypatch.setattr("app.services.ai.gemini_provider.asyncio.sleep", _fast_sleep)

    item = AIAnalysisInput(
        item_id="NVDA:1",
        symbol="NVDA",
        headline="NVIDIA Announces Next-Gen AI Platform",
        teaser="Official launch.",
        body="Full text.",
        source_name="Business Wire",
        novelty_score=0.95,
        is_recap=False,
        snapshot=None,
    )

    # 1. Transient 503 succeeds on 3rd attempt
    attempts_503 = 0

    async def fn_503(model: str, _prompt: str, _schema: dict[str, Any]) -> tuple[str, int]:
        nonlocal attempts_503
        attempts_503 += 1
        if attempts_503 < 3:
            raise RuntimeError("503 UNAVAILABLE: temporary backend hiccup")
        return _sample_extraction_json(), 250

    p_503 = GeminiAIProvider(Settings(gemini_api_key="test-key"), generate_fn=fn_503)
    out_503 = await p_503.analyze_single(item)
    assert attempts_503 == 3
    assert out_503.model_name == "gemini-3.5-flash-lite"

    # 2. 404 NOT_FOUND falls back across free-tier models only and caches working model
    tried_models: list[str] = []

    async def fn_404(model: str, _prompt: str, _schema: dict[str, Any]) -> tuple[str, int]:
        tried_models.append(model)
        if model == "gemini-3.5-flash-lite":
            raise RuntimeError("404 NOT_FOUND: model not found")
        return _sample_extraction_json(), 300

    p_404 = GeminiAIProvider(Settings(gemini_api_key="test-key"), generate_fn=fn_404)
    out_404 = await p_404.analyze_single(item)
    assert tried_models == ["gemini-3.5-flash-lite", "gemini-3.6-flash"]
    assert out_404.model_name == "gemini-3.6-flash"
    assert p_404.model_name == "gemini-3.6-flash"  # cached for subsequent requests

    # 3. 429 RESOURCE_EXHAUSTED raises AIQuotaExhaustedError immediately (ZERO retries!)
    calls_429 = 0

    async def fn_429(_model: str, _prompt: str, _schema: dict[str, Any]) -> tuple[str, int]:
        nonlocal calls_429
        calls_429 += 1
        raise RuntimeError("429 RESOURCE_EXHAUSTED: rate limit")

    p_429 = GeminiAIProvider(Settings(gemini_api_key="test-key"), generate_fn=fn_429)
    with pytest.raises(AIQuotaExhaustedError):
        await p_429.analyze_single(item)
    assert calls_429 == 1

    # 4. 400 API_KEY_INVALID raises immediately (ZERO retries) and triggers auth_error deferral
    calls_auth = 0

    async def fn_auth(_model: str, _prompt: str, _schema: dict[str, Any]) -> tuple[str, int]:
        nonlocal calls_auth
        calls_auth += 1
        raise RuntimeError("400 INVALID_ARGUMENT: API_KEY_INVALID")

    settings_auth = Settings(gemini_api_key="test-bad-key")
    analyzer = CatalystAnalyzer(
        settings_auth,
        provider=GeminiAIProvider(settings_auth, generate_fn=fn_auth),
    )
    with pytest.raises(AIQuotaDeferredError) as exc_info:
        await analyzer.analyze_batch([item], redis=redis_client)
    assert exc_info.value.reason == "auth_error"
    assert calls_auth == 1


@pytest.mark.asyncio
async def test_massive_403_snapshot_falls_back_to_delayed_aggs_with_clean_token(
    redis_client: aioredis.Redis,
) -> None:
    token_32 = "z9y8x7w6v5u4t3s2r1q0p9o8n7m6l5k4"
    now_dt = datetime(2026, 12, 16, 15, 30, tzinfo=timezone.utc)
    base_ts_ms = int((now_dt - timedelta(minutes=15)).timestamp() * 1000)

    def handler(request: httpx.Request) -> httpx.Response:
        # Must send sanitized single 32-char token, NEVER duplicated!
        assert request.headers.get("Authorization") == f"Bearer {token_32}"
        path = request.url.path
        if "/v2/snapshot/" in path:
            return httpx.Response(
                403,
                json={"status": "NOT_AUTHORIZED", "message": "Not entitled to snapshots."},
            )
        if "/range/1/day/" in path:
            daily = [
                {
                    "t": int((now_dt - timedelta(days=20 - i)).timestamp() * 1000),
                    "o": 140.0,
                    "h": 145.0,
                    "l": 139.0,
                    "c": 142.0 if i < 19 else 144.0,
                    "vw": 143.0,
                    "v": 40_000_000,
                }
                for i in range(20)
            ]
            return httpx.Response(200, json={"status": "DELAYED", "results": daily})
        if "/range/1/minute/" in path:
            assert request.url.params.get("sort") == "desc"
            # Returned descending (latest bar first) — client must reverse to chronological
            mins_desc = [
                {
                    "t": base_ts_ms - (i * 60_000),
                    "c": 148.5 if i < 5 else 145.0,
                    "vw": 147.0,
                    "v": 300_000 if i < 5 else 100_000,
                }
                for i in range(30)
            ]
            return httpx.Response(200, json={"status": "DELAYED", "results": mins_desc})
        return httpx.Response(404)

    settings = Settings(massive_api_key=f"{token_32} {token_32}")
    client = MassiveMarketDataClient(settings, transport=httpx.MockTransport(handler))
    snap = await client.fetch_ticker_snapshot("NVDA", redis=redis_client, now_utc=now_dt)

    assert snap is not None
    assert snap.provider == "massive"
    assert snap.data_freshness == "delayed"
    assert snap.delay_minutes == 15
    assert snap.last_price == 148.5
    assert snap.bid_ask_spread_pct is None
    assert snap.bid_price is None
    assert snap.ask_price is None
    assert snap.as_of_timestamp == datetime.fromtimestamp(base_ts_ms / 1000.0, tz=timezone.utc)
    assert snap.price_move_30m_pct is not None and snap.price_move_30m_pct > 2.0


def test_news_article_freshness_classification() -> None:
    now = datetime.now(timezone.utc)

    # Fresh primary SEC EDGAR filing -> live
    f_sec, lag_sec = classify_news_freshness(
        provider="sec_edgar",
        published_at=now - timedelta(seconds=45),
        ingested_at=now,
        is_synthetic=False,
    )
    assert f_sec == "live"
    assert lag_sec == 45

    # Fresh Company IR wire -> live
    f_ir, _ = classify_news_freshness(
        provider="company_ir",
        published_at=now - timedelta(seconds=120),
        ingested_at=now,
        is_synthetic=False,
    )
    assert f_ir == "live"

    # Lagged primary (> 300s) -> delayed
    f_lag, lag_big = classify_news_freshness(
        provider="sec_edgar",
        published_at=now - timedelta(minutes=10),
        ingested_at=now,
        is_synthetic=False,
    )
    assert f_lag == "delayed"
    assert lag_big == 600

    # Aggregated financial RSS -> always delayed
    f_rss, _ = classify_news_freshness(
        provider="financial_rss",
        published_at=now - timedelta(seconds=10),
        ingested_at=now,
        is_synthetic=False,
    )
    assert f_rss == "delayed"

    # Synthetic fixture -> synthetic
    f_syn, lag_syn = classify_news_freshness(
        provider="synthetic_fixture",
        published_at=now - timedelta(minutes=30),
        ingested_at=now,
        is_synthetic=True,
    )
    assert f_syn == "synthetic"
    assert lag_syn == 0

    # Verify serialize_article populates news_freshness & ingestion_lag_seconds
    art = NewsArticle(
        id=uuid.uuid4(),
        provider="company_ir",
        external_id="ir-fresh-1",
        url="https://example.com/ir-1",
        headline="Company Announces Milestone",
        source_name="Business Wire",
        source_credibility_tier=1,
        source_credibility_score=0.94,
        published_at=now - timedelta(seconds=30),
        ingested_at=now,
        novelty_score=0.99,
        is_recap=False,
        is_synthetic=False,
    )
    art.ticker_links = []
    art.story_cluster = None
    out = serialize_article(art)
    assert out.news_freshness == "live"
    assert out.ingestion_lag_seconds == 30


@pytest.mark.asyncio
async def test_production_performance_forces_include_synthetic_false_and_monitoring_gemini_only(
    db_session: AsyncSession,
    redis_client: aioredis.Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Seed synthetic signals first
    pipeline = StreamPipeline(get_settings())
    for ev in build_synthetic_replay_suite(run_id="prodperf"):
        await pipeline.enqueue_raw_news(redis_client, ev)
    await pipeline.drain_all_stages(db_session, redis_client, consumer_name="prodperf-worker")

    # Switch to production + AI_PROVIDER=openai to verify both guards simultaneously
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-should-be-ignored")
    monkeypatch.setenv("GEMINI_API_KEY", "not-aiza-length")
    get_settings.cache_clear()
    try:
        app = create_app()

        async def override_db():
            yield db_session

        app.dependency_overrides[get_db_session] = override_db
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            # Even with ?include_synthetic=true, production forces include_synthetic=False!
            perf_resp = await client.get(
                "/api/v1/signals/performance", params={"include_synthetic": "true"}
            )
            assert perf_resp.status_code == 200
            perf = perf_resp.json()
            assert perf["include_synthetic"] is False
            assert perf["total_signals"] == 0
            assert "NOT a historical trading backtest" in perf["methodology_note"]

            # Health & monitoring report Gemini-only even with AI_PROVIDER=openai
            health = (await client.get("/api/v1/health")).json()
            assert health["active_ai_provider"] == "gemini"
            assert health["gemini_only_enforced"] is True
            assert health["providers"]["openai_configured"] is False

            dash = (await client.get("/api/v1/monitoring/dashboard")).json()
            assert dash["ai_provider"]["provider_id"] == "gemini"
            assert dash["ai_provider"]["gemini_only_enforced"] is True
            assert dash["ai_provider"]["auto_paid_fallback"] is False
            assert dash["ai_provider"]["key_diagnostic"]["configured"] is True
            assert dash["ai_provider"]["key_diagnostic"]["matches_aiza_format"] is False
            assert "not-aiza-length" not in dash["ai_provider"]["key_diagnostic"]["hint"]
    finally:
        monkeypatch.setenv("ENVIRONMENT", "development")
        monkeypatch.setenv("AI_PROVIDER", "gemini")
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        get_settings.cache_clear()
