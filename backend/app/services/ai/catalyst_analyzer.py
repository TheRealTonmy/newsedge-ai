from __future__ import annotations

import hashlib
import logging
import re
import time
from typing import Any

import redis.asyncio as aioredis

from app.core.config import Settings, scrub_secrets
from app.schemas.market import MarketSnapshotData
from app.schemas.signal import CatalystExtraction
from app.services.ai.base import (
    AIAnalysisInput,
    AIAnalysisOutput,
    AIQuotaDeferredError,
    AIQuotaExhaustedError,
    BaseAIProvider,
)
from app.services.ai.gemini_provider import GeminiAIProvider, _is_transient_error
from app.services.quota.quota_manager import QuotaManager

logger = logging.getLogger(__name__)

_ADMIN_ONLY_SEC_RE = re.compile(r"\bItem 9\.01\b", re.IGNORECASE)
_MATERIAL_SEC_RE = re.compile(
    r"\bItem (1\.01|1\.02|1\.03|2\.01|2\.02|2\.03|2\.04|2\.05|2\.06|3\.01|3\.02|4\.01|4\.02|5\.02|7\.01|8\.01)\b",
    re.IGNORECASE,
)
_AUTH_ERROR_MARKERS = (
    "API_KEY_INVALID",
    "INVALID_API_KEY",
    "API KEY NOT VALID",
    "PERMISSION_DENIED",
    "UNAUTHENTICATED",
    "401",
    "403",
)


def _is_upstream_auth_error(exc: Exception) -> bool:
    upper = str(exc).upper()
    return any(marker in upper for marker in _AUTH_ERROR_MARKERS)


def build_ai_provider(settings: Settings) -> BaseAIProvider:
    """Factory locked strictly to Google Gemini Free Tier (OpenAI disabled)."""
    choice = (settings.ai_provider or "gemini").strip().lower()
    if choice != "gemini":
        logger.warning(
            "AI_PROVIDER='%s' ignored: NEWSEDGE AI is locked to Google Gemini only (OpenAI disabled).",
            choice,
        )
    return GeminiAIProvider(settings)


def _content_cache_key(symbol: str, headline: str) -> str:
    digest = hashlib.sha256(f"{symbol.upper()}|{headline.strip().lower()}".encode("utf-8")).hexdigest()[:24]
    return f"cache:ai:hash:{digest}"


def _estimate_tokens(items: list[AIAnalysisInput]) -> int:
    total_chars = sum(len(i.headline) + len(i.teaser or "") + len((i.body or "")[:2200]) + 400 for i in items)
    return max(350, total_chars // 4)


def _deterministic_prefilter(item: AIAnalysisInput) -> CatalystExtraction | None:
    """Zero-token deterministic Python filter saving Gemini free-tier quota."""
    if item.is_recap or item.novelty_score < 0.45:
        return CatalystExtraction(
            catalyst_type="RECAP_COMMENTARY",
            direction="NEUTRAL",
            materiality_score=20.0,
            priced_in_assessment="STALE_RECAP" if item.is_recap else "LIKELY_PRICED_IN",
            sentiment_score=0.0,
            is_breaking_news=False,
            urgency_tier="LOW_RECAP",
            stock_impact_score=15.0,
            is_official_announcement=False,
            is_market_moving=False,
            key_facts=["Filtered deterministically before AI call (recap or duplicate/stale novelty)."],
            risk_factors=["Low novelty or retrospective recap"],
            reasoning_summary="Deterministic rule engine bypassed AI call to preserve free-tier quota.",
            llm_confidence=0.80,
        )

    combined = f"{item.headline} {item.teaser or ''}"
    # Exhibit-only administrative 8-K without material item codes
    if _ADMIN_ONLY_SEC_RE.search(combined) and not _MATERIAL_SEC_RE.search(combined) and "8-k" in combined.lower():
        return CatalystExtraction(
            catalyst_type="OTHER",
            direction="NEUTRAL",
            materiality_score=22.0,
            priced_in_assessment="PARTIALLY_PRICED_IN",
            sentiment_score=0.0,
            is_breaking_news=False,
            urgency_tier="LOW_RECAP",
            stock_impact_score=18.0,
            is_official_announcement=True,
            is_market_moving=False,
            key_facts=["SEC 8-K exhibit-only filing without material item codes."],
            risk_factors=[],
            reasoning_summary="Deterministic SEC filter bypassed AI call for exhibit-only administrative filing.",
            llm_confidence=0.78,
        )

    return None


class CatalystAnalyzer:
    """Provider-independent orchestrator optimized for Google Gemini Free Tier.

    Cost-protection guarantees:
    - Never auto-switches from Gemini to OpenAI or any paid API.
    - Deduplicates via story-cluster & headline SHA-256 Redis cache.
    - Bypasses obvious recaps, duplicates, and exhibit-only SEC filings deterministically.
    - Batches up to GEMINI_MAX_BATCH_SIZE items into a single free-tier request.
    - Enforces RPM / TPM / RPD limits via QuotaManager and raises AIQuotaDeferredError
      so callers queue items for automatic retry after reset.
    """

    def __init__(
        self,
        settings: Settings,
        provider: BaseAIProvider | None = None,
    ) -> None:
        self.settings = settings
        self.provider: BaseAIProvider = provider or build_ai_provider(settings)

    @property
    def is_configured(self) -> bool:
        return self.provider.is_configured

    async def analyze(
        self,
        *,
        symbol: str,
        headline: str,
        teaser: str | None,
        body: str | None,
        source_name: str,
        novelty_score: float,
        is_recap: bool,
        snapshot: MarketSnapshotData | None,
        story_cluster_id: str | None = None,
        is_synthetic: bool = False,
        synthetic_hint: dict[str, Any] | None = None,
        redis: aioredis.Redis | None = None,
    ) -> tuple[CatalystExtraction, str] | None:
        item = AIAnalysisInput(
            item_id=f"{symbol}:single",
            symbol=symbol,
            headline=headline,
            teaser=teaser,
            body=body,
            source_name=source_name,
            novelty_score=novelty_score,
            is_recap=is_recap,
            snapshot=snapshot,
            story_cluster_id=story_cluster_id,
            is_synthetic=is_synthetic,
            synthetic_hint=synthetic_hint,
        )
        outputs = await self.analyze_batch([item], redis=redis)
        out = outputs.get(item.item_id)
        if out is None:
            return None
        return out.extraction, out.model_name

    async def analyze_batch(
        self,
        items: list[AIAnalysisInput],
        redis: aioredis.Redis | None = None,
    ) -> dict[str, AIAnalysisOutput]:
        results: dict[str, AIAnalysisOutput] = {}
        pending_for_ai: list[AIAnalysisInput] = []
        quota = QuotaManager(redis) if redis is not None else None

        for item in items:
            # 1. Synthetic fixtures always run offline deterministic evaluator
            if item.is_synthetic:
                ext, model_name = self._evaluate_synthetic(
                    headline=item.headline,
                    is_recap=item.is_recap,
                    synthetic_hint=item.synthetic_hint,
                )
                results[item.item_id] = AIAnalysisOutput(
                    extraction=ext,
                    model_name=model_name,
                    provider_id="synthetic_fixture",
                    tokens_used=0,
                )
                continue

            # 2. Redis Cache (story-cluster + content hash)
            if redis is not None:
                cached = await self._read_cache(redis, item)
                if cached is not None:
                    if quota:
                        await quota.record_cache_hit(self.provider.provider_id)
                    results[item.item_id] = cached
                    continue

            # 3. Deterministic rule pre-filter (saves free-tier RPD!)
            det = _deterministic_prefilter(item)
            if det is not None:
                if quota:
                    await quota.record_deterministic_bypass(self.provider.provider_id)
                results[item.item_id] = AIAnalysisOutput(
                    extraction=det,
                    model_name="deterministic-rule-engine-v1",
                    provider_id="deterministic",
                    tokens_used=0,
                )
                continue

            pending_for_ai.append(item)

        if not pending_for_ai:
            return results

        if not self.provider.is_configured:
            logger.warning(
                "Active AI provider '%s' not configured (set GEMINI_API_KEY); skipping live AI extraction for %d item(s).",
                self.provider.provider_id,
                len(pending_for_ai),
            )
            return results

        # Chunk into configured batch size (default 5)
        batch_size = max(1, self.settings.gemini_max_batch_size)
        for idx in range(0, len(pending_for_ai), batch_size):
            chunk = pending_for_ai[idx : idx + batch_size]
            if quota is not None and self.provider.provider_id == "gemini":
                decision = await quota.check_and_reserve(
                    provider="gemini",
                    rpm_limit=self.settings.effective_gemini_rpm,
                    tpm_limit=self.settings.gemini_tpm_limit,
                    rpd_limit=self.settings.effective_gemini_rpd,
                    estimated_tokens=_estimate_tokens(chunk),
                )
                if not decision.allowed:
                    raise AIQuotaDeferredError(
                        reason=decision.reason,
                        retry_at_epoch=decision.retry_at_epoch,
                    )

            try:
                chunk_out = await self.provider.analyze_batch(chunk)
            except AIQuotaExhaustedError as exc:
                safe_err = scrub_secrets(str(exc), self.settings)
                if quota is not None:
                    retry_at = await quota.record_upstream_429(
                        self.provider.provider_id,
                        is_daily_exhausted=exc.is_daily_exhausted,
                        error=safe_err,
                    )
                else:
                    retry_at = 0.0
                raise AIQuotaDeferredError(
                    reason="rpd_exhausted" if exc.is_daily_exhausted else "rpm_throttled",
                    retry_at_epoch=retry_at,
                ) from exc
            except Exception as exc:
                safe_err = scrub_secrets(str(exc), self.settings)
                if _is_upstream_auth_error(exc):
                    if quota is not None:
                        retry_at = await quota.record_auth_error(
                            self.provider.provider_id,
                            error=safe_err,
                            cooldown_seconds=300,
                        )
                    else:
                        retry_at = time.time() + 300.0
                    logger.warning(
                        "Upstream auth error for AI provider '%s'; entering 300s cooldown: %s",
                        self.provider.provider_id,
                        safe_err,
                    )
                    raise AIQuotaDeferredError(
                        reason="auth_error",
                        retry_at_epoch=retry_at,
                    ) from exc
                if _is_transient_error(exc):
                    retry_at = time.time() + 45.0
                    if quota is not None:
                        await quota.record_provider_event(
                            self.provider.provider_id, ok=False, error=safe_err
                        )
                    logger.warning(
                        "All Gemini free-tier models transiently unavailable; deferring batch 45s: %s",
                        safe_err,
                    )
                    raise AIQuotaDeferredError(
                        reason="upstream_unavailable",
                        retry_at_epoch=retry_at,
                    ) from exc
                if quota is not None:
                    await quota.record_provider_event(
                        self.provider.provider_id, ok=False, error=safe_err
                    )
                raise

            total_tokens = sum(o.tokens_used for o in chunk_out.values())
            if quota is not None:
                await quota.record_success(
                    self.provider.provider_id,
                    tokens_used=total_tokens,
                    items_count=len(chunk),
                )

            for item in chunk:
                out = chunk_out.get(item.item_id)
                if out is not None:
                    results[item.item_id] = out
                    if redis is not None:
                        await self._write_cache(redis, item, out)

        return results

    async def _read_cache(
        self, redis: aioredis.Redis, item: AIAnalysisInput
    ) -> AIAnalysisOutput | None:
        keys = [_content_cache_key(item.symbol, item.headline)]
        if item.story_cluster_id:
            keys.insert(0, f"cache:ai:cluster:{item.story_cluster_id}:{item.symbol.upper()}")
        for key in keys:
            raw = await redis.get(key)
            if raw:
                try:
                    ext = CatalystExtraction.model_validate_json(raw)
                    return AIAnalysisOutput(
                        extraction=ext,
                        model_name=f"{self.provider.model_name}:cached",
                        provider_id=self.provider.provider_id,
                        tokens_used=0,
                        served_from_cache=True,
                    )
                except Exception:
                    continue
        return None

    async def _write_cache(
        self, redis: aioredis.Redis, item: AIAnalysisInput, output: AIAnalysisOutput
    ) -> None:
        payload = output.extraction.model_dump_json()
        ttl = self.settings.ai_cache_ttl_seconds
        await redis.set(_content_cache_key(item.symbol, item.headline), payload, ex=ttl)
        if item.story_cluster_id:
            await redis.set(
                f"cache:ai:cluster:{item.story_cluster_id}:{item.symbol.upper()}",
                payload,
                ex=ttl,
            )

    @staticmethod
    def _evaluate_synthetic(
        *,
        headline: str,
        is_recap: bool,
        synthetic_hint: dict[str, Any] | None,
    ) -> tuple[CatalystExtraction, str]:
        if synthetic_hint:
            extraction = CatalystExtraction.model_validate(synthetic_hint)
            return extraction, "synthetic-deterministic-evaluator-v1"

        lowered = headline.lower()
        if any(k in lowered for k in ("offering", "dilution", "shelf", "warrant")):
            return (
                CatalystExtraction(
                    catalyst_type="DILUTION_OFFERING",
                    direction="BEARISH",
                    materiality_score=85.0,
                    priced_in_assessment="FRESH_CATALYST",
                    sentiment_score=-0.85,
                    is_breaking_news=True,
                    urgency_tier="HIGH",
                    stock_impact_score=82.0,
                    is_official_announcement=True,
                    is_market_moving=True,
                    has_dilution_risk=True,
                    key_facts=["[SYNTHETIC] Equity dilution keyword detected"],
                    risk_factors=["[SYNTHETIC] Shareholder dilution overhang"],
                    reasoning_summary="[SYNTHETIC] Deterministic test evaluation detected equity dilution risk.",
                    llm_confidence=0.90,
                ),
                "synthetic-deterministic-evaluator-v1",
            )
        if is_recap:
            return (
                CatalystExtraction(
                    catalyst_type="RECAP_COMMENTARY",
                    direction="NEUTRAL",
                    materiality_score=20.0,
                    priced_in_assessment="STALE_RECAP",
                    sentiment_score=0.0,
                    is_breaking_news=False,
                    urgency_tier="LOW_RECAP",
                    stock_impact_score=10.0,
                    is_official_announcement=False,
                    is_market_moving=False,
                    key_facts=["[SYNTHETIC] Retrospective recap article"],
                    risk_factors=["[SYNTHETIC] Not a fresh catalyst"],
                    reasoning_summary="[SYNTHETIC] Deterministic test evaluation flagged recap headline.",
                    llm_confidence=0.85,
                ),
                "synthetic-deterministic-evaluator-v1",
            )
        return (
            CatalystExtraction(
                catalyst_type="OTHER",
                direction="NEUTRAL",
                materiality_score=40.0,
                priced_in_assessment="PARTIALLY_PRICED_IN",
                sentiment_score=0.0,
                is_breaking_news=False,
                urgency_tier="STANDARD",
                stock_impact_score=30.0,
                is_official_announcement=False,
                is_market_moving=False,
                key_facts=["[SYNTHETIC] Unclassified synthetic test fixture"],
                risk_factors=["[SYNTHETIC] Synthetic test data only"],
                reasoning_summary="[SYNTHETIC] Deterministic fallback for fixture without catalyst hint.",
                llm_confidence=0.60,
            ),
            "synthetic-deterministic-evaluator-v1",
        )
