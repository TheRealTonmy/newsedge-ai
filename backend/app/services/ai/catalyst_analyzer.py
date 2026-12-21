from __future__ import annotations

import json
import logging
from typing import Any

from openai import AsyncOpenAI

from app.core.config import Settings
from app.schemas.market import MarketSnapshotData
from app.schemas.signal import CatalystExtraction

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """You are an institutional financial news analyst extracting structured catalyst facts for a quantitative signal engine.

STRICT RULES:
1. NEVER recommend BUY, SELL, or HOLD. Only extract factual catalyst attributes.
2. Flag ANY equity dilution, secondary/public stock offering, ATM shelf, convertible note, or warrant overhang as has_dilution_risk=true.
3. Flag ANY SEC investigation, subpoena, FDA Complete Response Letter, clinical hold, or DOJ/FTC probe as has_regulatory_risk=true.
4. Flag ANY going-concern warning, bankruptcy/Chapter 11, or debt covenant default as has_going_concern_risk=true.
5. Distinguish genuinely fresh material catalysts from recaps, previews, or unverified rumors.
6. Only rely on facts present in the article and market snapshot provided. Never invent figures or quotes.
"""

_CATALYST_JSON_SCHEMA: dict[str, Any] = {
    "name": "catalyst_extraction",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "catalyst_type": {
                "type": "string",
                "enum": [
                    "EARNINGS_BEAT_RAISE",
                    "EARNINGS_MISS_CUT",
                    "GUIDANCE_UPGRADE",
                    "GUIDANCE_DOWNGRADE",
                    "FDA_APPROVAL",
                    "FDA_CRL_REJECTION",
                    "M_AND_A_TARGET",
                    "M_AND_A_ACQUIRER",
                    "CONTRACT_PARTNERSHIP",
                    "DILUTION_OFFERING",
                    "SEC_LEGAL_PROBE",
                    "ANALYST_RATING",
                    "MACRO_SECTOR",
                    "RUMOR_UNVERIFIED",
                    "RECAP_COMMENTARY",
                    "OTHER",
                ],
            },
            "direction": {
                "type": "string",
                "enum": ["BULLISH", "BEARISH", "NEUTRAL", "MIXED"],
            },
            "materiality_score": {"type": "number"},
            "priced_in_assessment": {
                "type": "string",
                "enum": [
                    "FRESH_CATALYST",
                    "PARTIALLY_PRICED_IN",
                    "LIKELY_PRICED_IN",
                    "STALE_RECAP",
                ],
            },
            "has_dilution_risk": {"type": "boolean"},
            "has_regulatory_risk": {"type": "boolean"},
            "has_going_concern_risk": {"type": "boolean"},
            "key_facts": {"type": "array", "items": {"type": "string"}},
            "risk_factors": {"type": "array", "items": {"type": "string"}},
            "reasoning_summary": {"type": "string"},
            "llm_confidence": {"type": "number"},
        },
        "required": [
            "catalyst_type",
            "direction",
            "materiality_score",
            "priced_in_assessment",
            "has_dilution_risk",
            "has_regulatory_risk",
            "has_going_concern_risk",
            "key_facts",
            "risk_factors",
            "reasoning_summary",
            "llm_confidence",
        ],
    },
}


class CatalystAnalyzer:
    """OpenAI Structured Outputs catalyst extractor.

    - Live articles (`is_synthetic=False`): returns None if OPENAI_API_KEY is unset
      (never fabricates AI analysis).
    - Synthetic test fixtures (`is_synthetic=True`): delegates to deterministic
      offline evaluator labeled `synthetic-deterministic-evaluator-v1`.
    """

    def __init__(self, settings: Settings, client: AsyncOpenAI | None = None) -> None:
        self.settings = settings
        self._client = client

    @property
    def is_configured(self) -> bool:
        return self._client is not None or self.settings.openai_configured

    def _get_client(self) -> AsyncOpenAI:
        if self._client is None:
            self._client = AsyncOpenAI(
                api_key=self.settings.openai_api_key,
                timeout=self.settings.openai_timeout_seconds,
            )
        return self._client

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
        is_synthetic: bool = False,
        synthetic_hint: dict[str, Any] | None = None,
    ) -> tuple[CatalystExtraction, str] | None:
        if is_synthetic:
            return self._evaluate_synthetic(
                headline=headline,
                is_recap=is_recap,
                synthetic_hint=synthetic_hint,
            )

        if not self.is_configured:
            logger.warning(
                "OPENAI_API_KEY not configured; skipping live AI catalyst extraction for %s",
                symbol,
            )
            return None

        tape_context = (
            json.dumps(snapshot.model_dump(mode="json"), default=str)
            if snapshot is not None
            else "NO_LIVE_MARKET_SNAPSHOT_AVAILABLE"
        )
        user_payload = (
            f"SYMBOL: {symbol}\n"
            f"SOURCE: {source_name}\n"
            f"NOVELTY_SCORE: {novelty_score:.2f}\n"
            f"IS_RECAP_FLAG: {is_recap}\n"
            f"HEADLINE: {headline}\n"
            f"TEASER: {teaser or ''}\n"
            f"BODY: {(body or '')[:3000]}\n"
            f"MARKET_SNAPSHOT: {tape_context}"
        )

        client = self._get_client()
        response = await client.chat.completions.create(
            model=self.settings.openai_model,
            temperature=0.0,
            response_format={
                "type": "json_schema",
                "json_schema": _CATALYST_JSON_SCHEMA,
            },
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_payload},
            ],
        )
        content = response.choices[0].message.content
        if not content:
            return None
        parsed = CatalystExtraction.model_validate_json(content)
        return parsed, self.settings.openai_model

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
                key_facts=["[SYNTHETIC] Unclassified synthetic test fixture"],
                risk_factors=["[SYNTHETIC] Synthetic test data only"],
                reasoning_summary="[SYNTHETIC] Deterministic fallback for fixture without catalyst hint.",
                llm_confidence=0.60,
            ),
            "synthetic-deterministic-evaluator-v1",
        )
