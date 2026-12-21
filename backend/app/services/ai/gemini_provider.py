from __future__ import annotations

import asyncio
import json
import logging
import random
from collections.abc import Awaitable, Callable
from typing import Any

from app.core.config import FREE_TIER_MODEL_FALLBACK_ORDER, Settings, scrub_secrets
from app.schemas.signal import BatchCatalystResponse, CatalystExtraction
from app.services.ai.base import (
    AIAnalysisInput,
    AIAnalysisOutput,
    AIQuotaExhaustedError,
    BaseAIProvider,
    SYSTEM_PROMPT,
)

logger = logging.getLogger(__name__)

_AUTH_MARKERS = (
    "API_KEY_INVALID",
    "INVALID_API_KEY",
    "API KEY NOT VALID",
    "PERMISSION_DENIED",
    "UNAUTHENTICATED",
    "401",
    "403",
)
_NOT_FOUND_MARKERS = ("404", "NOT_FOUND", "MODEL NOT FOUND", "NOT FOUND")
_TRANSIENT_MARKERS = (
    "500",
    "502",
    "503",
    "504",
    "UNAVAILABLE",
    "DEADLINE_EXCEEDED",
    "INTERNAL",
    "TIMEOUT",
    "TIMED OUT",
    "CONNECTION",
)


def _format_item_prompt(item: AIAnalysisInput) -> str:
    tape_context = (
        json.dumps(item.snapshot.model_dump(mode="json"), default=str)
        if item.snapshot is not None
        else "NO_MARKET_SNAPSHOT_AVAILABLE"
    )
    return (
        f"ITEM_ID: {item.item_id}\n"
        f"SYMBOL: {item.symbol}\n"
        f"SOURCE: {item.source_name}\n"
        f"NOVELTY_SCORE: {item.novelty_score:.2f}\n"
        f"IS_RECAP_FLAG: {item.is_recap}\n"
        f"HEADLINE: {item.headline}\n"
        f"TEASER: {item.teaser or ''}\n"
        f"BODY: {(item.body or '')[:2200]}\n"
        f"MARKET_SNAPSHOT: {tape_context}"
    )


def _is_429_error(exc: Exception) -> tuple[bool, bool]:
    msg = str(exc).upper()
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    is_429 = code == 429 or "429" in msg or "RESOURCE_EXHAUSTED" in msg or "QUOTA" in msg
    is_daily = (
        "PER_DAY" in msg
        or "PERDAY" in msg
        or "PER DAY" in msg
        or "DAILY" in msg
        or "RPD" in msg
    )
    return is_429, is_daily


def _is_auth_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if code in (401, 403):
        return True
    upper = str(exc).upper()
    return any(m in upper for m in _AUTH_MARKERS)


def _is_not_found_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if code == 404:
        return True
    upper = str(exc).upper()
    return any(m in upper for m in _NOT_FOUND_MARKERS)


def _is_transient_error(exc: Exception) -> bool:
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError, ConnectionError, OSError)):
        return True
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if code in (500, 502, 503, 504):
        return True
    upper = str(exc).upper()
    return any(m in upper for m in _TRANSIENT_MARKERS)


class GeminiAIProvider(BaseAIProvider):
    """Google Gemini AI Studio Free-Tier provider (google-genai SDK v3.x).

    Default model: gemini-3.5-flash-lite (verified 15 RPM / 250K TPM / 500 RPD free).
    Supports free-tier-only fallback across eligible models on 404 NOT_FOUND.
    Never falls back to paid models or OpenAI.
    """

    provider_id = "gemini"
    is_free_tier = True

    def __init__(
        self,
        settings: Settings,
        generate_fn: Callable[[str, str, dict[str, Any]], Awaitable[tuple[str, int]]] | None = None,
    ) -> None:
        self.settings = settings
        self._generate_fn = generate_fn
        self._client: Any = None
        self._active_model: str = settings.resolved_gemini_model

    @property
    def model_name(self) -> str:
        return self._active_model

    @property
    def is_configured(self) -> bool:
        return self._generate_fn is not None or self.settings.gemini_configured

    def _get_client(self) -> Any:
        if self._client is None:
            from google import genai  # lazy import keeps SDK modular
            from google.genai import types

            timeout_ms = max(1000, int(self.settings.gemini_timeout_seconds * 1000))
            self._client = genai.Client(
                api_key=self.settings.clean_gemini_api_key,
                http_options=types.HttpOptions(
                    timeout=timeout_ms,
                    retry_options=types.HttpRetryOptions(attempts=1),
                ),
            )
        return self._client

    def _candidate_models(self) -> list[str]:
        ordered = [self._active_model]
        for fallback in FREE_TIER_MODEL_FALLBACK_ORDER:
            if fallback not in ordered:
                ordered.append(fallback)
        return ordered

    async def _call_single_model(
        self, model: str, prompt: str, json_schema: dict[str, Any]
    ) -> tuple[str, int]:
        if self._generate_fn is not None:
            return await self._generate_fn(model, prompt, json_schema)

        from google.genai import types

        client = self._get_client()
        response = await client.aio.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_json_schema=json_schema,
                automatic_continuation=False,
            ),
        )
        text = getattr(response, "text", None) or ""
        usage = getattr(response, "usage_metadata", None)
        tokens_used = int(getattr(usage, "total_token_count", 0) or 0) if usage else 0
        if not text:
            raise ValueError("Gemini returned empty response body.")
        return text, tokens_used

    async def _invoke(
        self, prompt: str, json_schema: dict[str, Any]
    ) -> tuple[str, int, str]:
        candidates = self._candidate_models()
        last_not_found: Exception | None = None
        last_recoverable_error: Exception | None = None

        for idx, candidate in enumerate(candidates):
            for attempt in range(3):
                try:
                    text, tokens = await self._call_single_model(candidate, prompt, json_schema)
                    self._active_model = candidate
                    return text, tokens, candidate
                except AIQuotaExhaustedError:
                    raise
                except Exception as exc:
                    is_429, is_daily = _is_429_error(exc)
                    if is_429:
                        raise AIQuotaExhaustedError(
                            scrub_secrets(str(exc), self.settings),
                            is_daily_exhausted=is_daily,
                        ) from exc
                    if _is_auth_error(exc):
                        raise
                    if _is_not_found_error(exc):
                        last_not_found = exc
                        if idx < len(candidates) - 1:
                            logger.warning(
                                "Gemini free-tier model '%s' unavailable (404); trying fallback '%s': %s",
                                candidate,
                                candidates[idx + 1],
                                scrub_secrets(str(exc), self.settings),
                            )
                        break
                    if _is_transient_error(exc):
                        if attempt < 2:
                            backoff = (0.4 if attempt == 0 else 0.9) + random.uniform(0.0, 0.15)
                            logger.warning(
                                "Transient Gemini error on '%s' (attempt %d/3); retrying in %.2fs: %s",
                                candidate,
                                attempt + 1,
                                backoff,
                                scrub_secrets(str(exc), self.settings),
                            )
                            await asyncio.sleep(backoff)
                            continue
                        last_recoverable_error = exc
                        if idx < len(candidates) - 1:
                            logger.warning(
                                "Gemini free-tier model '%s' remained unavailable after 3 attempts; trying fallback '%s': %s",
                                candidate,
                                candidates[idx + 1],
                                scrub_secrets(str(exc), self.settings),
                            )
                        break
                    raise

        if last_recoverable_error is not None:
            raise last_recoverable_error
        if last_not_found is not None:
            raise last_not_found
        raise RuntimeError("No eligible Gemini free-tier model succeeded.")

    async def analyze_single(self, item: AIAnalysisInput) -> AIAnalysisOutput:
        schema = CatalystExtraction.model_json_schema()
        text, tokens, used_model = await self._invoke(_format_item_prompt(item), schema)
        parsed = CatalystExtraction.model_validate_json(text)
        return AIAnalysisOutput(
            extraction=parsed,
            model_name=used_model,
            provider_id=self.provider_id,
            tokens_used=tokens,
        )

    async def analyze_batch(
        self, items: list[AIAnalysisInput]
    ) -> dict[str, AIAnalysisOutput]:
        if not items:
            return {}
        if len(items) == 1:
            single = await self.analyze_single(items[0])
            return {items[0].item_id: single}

        blocks = [_format_item_prompt(it) for it in items]
        prompt = (
            "Analyze each financial news item below independently and return a structured "
            "item entry matching its exact ITEM_ID.\n\n"
            + "\n---\n".join(blocks)
        )
        schema = BatchCatalystResponse.model_json_schema()
        text, tokens, used_model = await self._invoke(prompt, schema)
        parsed = BatchCatalystResponse.model_validate_json(text)
        results: dict[str, AIAnalysisOutput] = {}
        per_item_tokens = max(1, tokens // max(1, len(parsed.items))) if tokens else 0
        for entry in parsed.items:
            results[entry.item_id] = AIAnalysisOutput(
                extraction=entry.analysis,
                model_name=used_model,
                provider_id=self.provider_id,
                tokens_used=per_item_tokens,
            )
        return results
