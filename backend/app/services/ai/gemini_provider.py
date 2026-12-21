from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from app.core.config import Settings
from app.schemas.signal import BatchCatalystResponse, CatalystExtraction
from app.services.ai.base import (
    AIAnalysisInput,
    AIAnalysisOutput,
    AIQuotaExhaustedError,
    BaseAIProvider,
    SYSTEM_PROMPT,
)

logger = logging.getLogger(__name__)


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


class GeminiAIProvider(BaseAIProvider):
    """Google Gemini AI Studio Free-Tier provider (google-genai SDK v3.x).

    Default model: gemini-3.5-flash-lite (verified 15 RPM / 250K TPM / 500 RPD free).
    Selectable: gemini-3.8-flash (verified 5 RPM / 250K TPM / 20 RPD free).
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

    @property
    def model_name(self) -> str:
        return self.settings.gemini_model

    @property
    def is_configured(self) -> bool:
        return self._generate_fn is not None or self.settings.gemini_configured

    def _get_client(self) -> Any:
        if self._client is None:
            from google import genai  # lazy import keeps SDK modular

            self._client = genai.Client(api_key=self.settings.gemini_api_key)
        return self._client

    async def _invoke(
        self, prompt: str, json_schema: dict[str, Any]
    ) -> tuple[str, int]:
        if self._generate_fn is not None:
            try:
                return await self._generate_fn(self.model_name, prompt, json_schema)
            except AIQuotaExhaustedError:
                raise
            except Exception as exc:
                is_429, is_daily = _is_429_error(exc)
                if is_429:
                    raise AIQuotaExhaustedError(str(exc), is_daily_exhausted=is_daily) from exc
                raise

        from google.genai import types

        client = self._get_client()
        try:
            response = await client.aio.models.generate_content(
                model=self.model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    response_mime_type="application/json",
                    response_json_schema=json_schema,
                    automatic_continuation=False,
                ),
            )
        except Exception as exc:
            is_429, is_daily = _is_429_error(exc)
            if is_429:
                raise AIQuotaExhaustedError(str(exc), is_daily_exhausted=is_daily) from exc
            raise

        text = getattr(response, "text", None) or ""
        usage = getattr(response, "usage_metadata", None)
        tokens_used = int(getattr(usage, "total_token_count", 0) or 0) if usage else 0
        if not text:
            raise ValueError("Gemini returned empty response body.")
        return text, tokens_used

    async def analyze_single(self, item: AIAnalysisInput) -> AIAnalysisOutput:
        schema = CatalystExtraction.model_json_schema()
        text, tokens = await self._invoke(_format_item_prompt(item), schema)
        parsed = CatalystExtraction.model_validate_json(text)
        return AIAnalysisOutput(
            extraction=parsed,
            model_name=self.model_name,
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
        text, tokens = await self._invoke(prompt, schema)
        parsed = BatchCatalystResponse.model_validate_json(text)
        results: dict[str, AIAnalysisOutput] = {}
        per_item_tokens = max(1, tokens // max(1, len(parsed.items))) if tokens else 0
        for entry in parsed.items:
            results[entry.item_id] = AIAnalysisOutput(
                extraction=entry.analysis,
                model_name=self.model_name,
                provider_id=self.provider_id,
                tokens_used=per_item_tokens,
            )
        return results
