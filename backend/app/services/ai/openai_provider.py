from __future__ import annotations

from typing import Any

from app.core.config import Settings
from app.schemas.signal import CatalystExtraction
from app.services.ai.base import (
    AIAnalysisInput,
    AIAnalysisOutput,
    AIQuotaExhaustedError,
    BaseAIProvider,
    SYSTEM_PROMPT,
)


class OptionalOpenAIProvider(BaseAIProvider):
    """Optional plugin adapter for OpenAI.

    NEVER invoked automatically when AI_PROVIDER=gemini.
    Uses lazy import so the `openai` package is NOT a mandatory dependency.
    """

    provider_id = "openai"
    is_free_tier = False

    def __init__(self, settings: Settings, client: Any = None) -> None:
        self.settings = settings
        self._client = client

    @property
    def model_name(self) -> str:
        return self.settings.openai_model

    @property
    def is_configured(self) -> bool:
        return self._client is not None or self.settings.openai_configured

    def _get_client(self) -> Any:
        if self._client is None:
            try:
                from openai import AsyncOpenAI  # type: ignore[import-not-found]
            except ImportError as exc:
                raise RuntimeError(
                    "Optional 'openai' package is not installed. "
                    "Use default AI_PROVIDER=gemini or install openai explicitly."
                ) from exc
            self._client = AsyncOpenAI(
                api_key=self.settings.openai_api_key,
                timeout=self.settings.openai_timeout_seconds,
            )
        return self._client

    async def analyze_single(self, item: AIAnalysisInput) -> AIAnalysisOutput:
        client = self._get_client()
        schema = CatalystExtraction.model_json_schema()
        user_content = (
            f"SYMBOL: {item.symbol}\nSOURCE: {item.source_name}\n"
            f"HEADLINE: {item.headline}\nTEASER: {item.teaser or ''}\n"
            f"BODY: {(item.body or '')[:2200]}"
        )
        try:
            resp = await client.chat.completions.create(
                model=self.model_name,
                temperature=0.0,
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": "catalyst", "schema": schema},
                },
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_content},
                ],
            )
        except Exception as exc:
            if "429" in str(exc) or "rate_limit" in str(exc).lower():
                raise AIQuotaExhaustedError(str(exc), is_daily_exhausted=False) from exc
            raise
        content = resp.choices[0].message.content
        if not content:
            raise ValueError("OpenAI returned empty response body.")
        usage = getattr(resp, "usage", None)
        tokens = int(getattr(usage, "total_tokens", 0) or 0) if usage else 0
        return AIAnalysisOutput(
            extraction=CatalystExtraction.model_validate_json(content),
            model_name=self.model_name,
            provider_id=self.provider_id,
            tokens_used=tokens,
        )

    async def analyze_batch(
        self, items: list[AIAnalysisInput]
    ) -> dict[str, AIAnalysisOutput]:
        results: dict[str, AIAnalysisOutput] = {}
        for item in items:
            results[item.item_id] = await self.analyze_single(item)
        return results
