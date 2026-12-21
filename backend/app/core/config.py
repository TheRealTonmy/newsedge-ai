from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
import re
from typing import Any, Optional

from pydantic import Field
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

_BACKEND_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"

# Verified Google AI Studio Free-Tier Flash model limits (Dec 2026).
# NOTE: gemini-2.5-flash, gemini-3.5-flash, gemini-2.5-pro, and gemini-3.7-flash are deprecated.
GEMINI_FREE_TIER_LIMITS: dict[str, dict[str, int]] = {
    "gemini-3.5-flash-lite": {"rpm": 15, "tpm": 250_000, "rpd": 500},
    "gemini-3.1-flash-lite": {"rpm": 15, "tpm": 250_000, "rpd": 500},
    "gemini-3.6-flash": {"rpm": 10, "tpm": 250_000, "rpd": 250},
    "gemini-3.8-flash": {"rpm": 5, "tpm": 250_000, "rpd": 20},
    "gemini-4-hydrogen": {"rpm": 10, "tpm": 250_000, "rpd": 250},
}

DEPRECATED_GEMINI_MODEL_MAP: dict[str, str] = {
    "gemini-2.5-flash": "gemini-3.5-flash-lite",
    "gemini-3.5-flash": "gemini-3.6-flash",
    "gemini-2.5-pro": "gemini-3.8-flash",
    "gemini-3.7-flash": "gemini-3.8-flash",
}

FREE_TIER_MODEL_FALLBACK_ORDER: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.1-flash-lite",
    "gemini-3.8-flash",
    "gemini-4-hydrogen",
)

_TOKEN_PREFIX_RE = re.compile(
    r"^(?:Bearer\s+|(?:GEMINI|MASSIVE|FINNHUB|BENZINGA)_API_KEY\s*=\s*)",
    re.IGNORECASE,
)


def sanitize_api_token(raw: str | None) -> str | None:
    """Clean whitespace, surrounding quotes, accidental prefixes, and duplicated paste tokens."""
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None

    # Strip matching surrounding single or double quotes
    while len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ("'", '"'):
        cleaned = cleaned[1:-1].strip()

    # Strip accidental "Bearer " or "ENV_VAR=" prefixes
    cleaned = _TOKEN_PREFIX_RE.sub("", cleaned).strip()
    while len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ("'", '"'):
        cleaned = cleaned[1:-1].strip()

    if not cleaned:
        return None

    # Collapse accidental duplicated pastes like "<token> <token>"
    parts = cleaned.split()
    if len(parts) >= 2 and len(set(parts)) == 1:
        return parts[0]

    return cleaned


def diagnose_gemini_key_shape(raw_or_clean: str | None) -> dict[str, Any]:
    """Return strictly non-secret structural metadata about GEMINI_API_KEY."""
    cleaned = sanitize_api_token(raw_or_clean)
    if not cleaned:
        return {
            "configured": False,
            "matches_aiza_format": False,
            "length": 0,
            "hint": (
                "GEMINI_API_KEY is not set. Create a free Google AI Studio API key "
                "(39-char AIza... or AQ....) at https://aistudio.google.com/apikey."
            ),
        }
    matches = (len(cleaned) == 39 and cleaned.startswith("AIza")) or (
        cleaned.startswith("AQ.") and 40 <= len(cleaned) <= 80
    )
    if matches:
        hint = "Key matches Google AI Studio API key format."
    else:
        hint = (
            f"Key length is {len(cleaned)} and does not match Google AI Studio's "
            "API key format (39-character AIza... or AQ....). Generate a key at "
            "https://aistudio.google.com/apikey."
        )
    return {
        "configured": True,
        "matches_aiza_format": matches,
        "length": len(cleaned),
        "hint": hint,
    }


def scrub_secrets(text: str, settings: "Settings | None" = None) -> str:
    """Redact any configured raw or cleaned API keys/tokens (>= 6 chars) from log or error text."""
    if not text:
        return text
    cfg = settings if settings is not None else get_settings()
    candidates: set[str] = set()
    raw_fields = (
        cfg.gemini_api_key,
        cfg.clean_gemini_api_key,
        cfg.massive_api_key,
        cfg.clean_massive_api_key,
        cfg.finnhub_api_key,
        cfg.clean_finnhub_api_key,
        cfg.benzinga_api_key,
        cfg.openai_api_key,
        cfg.api_auth_token,
        cfg.expo_access_token,
        cfg.discord_webhook_url,
    )
    for val in raw_fields:
        if not val:
            continue
        stripped = val.strip()
        if len(stripped) >= 6:
            candidates.add(stripped)
        for part in stripped.split():
            if len(part) >= 6:
                candidates.add(part)

    redacted = text
    for secret in sorted(candidates, key=len, reverse=True):
        if secret in redacted:
            redacted = redacted.replace(secret, "<REDACTED>")
    return redacted


class Settings(BaseSettings):
    """Typed runtime configuration — Free-First Google Gemini Architecture.

    Required for live AI analysis: GEMINI_API_KEY (Google AI Studio Free Tier).
    Optional (never required for startup): BENZINGA_API_KEY, FINNHUB_API_KEY,
    MASSIVE_API_KEY. OpenAI is permanently disabled (Gemini-only architecture).
    """

    model_config = SettingsConfigDict(
        env_file=str(_BACKEND_ENV_FILE),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        if os.environ.get("NEWSEDGE_IGNORE_DOTENV") == "1":
            return (init_settings, env_settings, file_secret_settings)
        # Allow explicit backend/.env to override stale container environment variables
        return (init_settings, dotenv_settings, env_settings, file_secret_settings)

    # Environment
    environment: str = "development"
    log_level: str = "INFO"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: list[str] = Field(default_factory=lambda: ["*"])
    enable_background_workers: bool = False

    # Persistence & Streams
    database_url: str = (
        "postgresql+asyncpg://newsedge:newsedge_local_dev@127.0.0.1:5432/newsedge"
    )
    test_database_url: str = (
        "postgresql+asyncpg://newsedge:newsedge_local_dev@127.0.0.1:5432/newsedge_test"
    )
    redis_url: str = "redis://127.0.0.1:6379/0"

    # Primary AI Provider — Google Gemini Free Tier ONLY
    ai_provider: str = "gemini"
    gemini_api_key: Optional[str] = None
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_timeout_seconds: float = 25.0
    gemini_max_batch_size: int = 5
    gemini_rpm_limit: Optional[int] = None
    gemini_tpm_limit: int = 250_000
    gemini_rpd_limit: Optional[int] = None
    ai_cache_ttl_seconds: int = 86_400

    # Legacy inert fields (OpenAI permanently disabled — Gemini only)
    openai_api_key: Optional[str] = None
    openai_model: str = "gpt-4o"
    openai_timeout_seconds: float = 20.0

    # Free Financial News Sources (active by default, zero API keys required)
    enable_free_news_sources: bool = True
    sec_edgar_user_agent: str = "NewsEdgeAIArchitect admin@newsedge.example.com"
    news_poll_interval_seconds: int = 60

    # Optional News Providers (never required)
    benzinga_api_key: Optional[str] = None
    benzinga_rest_url: str = "https://api.benzinga.com/api/v2/news"
    benzinga_ws_url: str = "wss://api.benzinga.com/api/v1/news/stream"
    benzinga_poll_interval_seconds: int = 10

    finnhub_api_key: Optional[str] = None
    finnhub_rest_url: str = "https://finnhub.io/api/v1"
    finnhub_ws_url: str = "wss://ws.finnhub.io"
    finnhub_poll_interval_seconds: int = 15

    # Free Market Data Sources (active by default, zero API keys required)
    enable_free_market_sources: bool = True
    free_market_cache_ttl_seconds: int = 20

    # Optional Market Data Provider (Massive — formerly Polygon.io)
    massive_api_key: Optional[str] = None
    massive_base_url: str = "https://api.massive.com"
    massive_cache_ttl_seconds: int = 5

    # Push notifications (Expo / APNs)
    expo_push_url: str = "https://exp.host/--/api/v2/push/send"
    expo_access_token: Optional[str] = None
    push_cooldown_seconds: int = 900

    # Security & Rate Limiting
    api_auth_token: Optional[str] = None
    rate_limit_requests_per_minute: int = 120

    # Developer Synthetic Replay (must be False in production)
    allow_synthetic_replay: bool = True

    # Phase 2: Discord webhook integration (never hardcoded)
    discord_webhook_url: Optional[str] = None
    discord_enabled: bool = True
    discord_min_signal_score: float = 75.0
    discord_signal_types: list[str] = Field(default_factory=lambda: ["BUY", "BEARISH"])
    discord_alert_tickers: list[str] = Field(default_factory=list)
    discord_include_synthetic: bool = False
    discord_cooldown_seconds: int = 900

    @property
    def clean_discord_webhook_url(self) -> Optional[str]:
        return sanitize_api_token(self.discord_webhook_url)

    @property
    def discord_configured(self) -> bool:
        return bool(self.clean_discord_webhook_url)

    @property
    def clean_gemini_api_key(self) -> Optional[str]:
        return sanitize_api_token(self.gemini_api_key)

    @property
    def clean_massive_api_key(self) -> Optional[str]:
        return sanitize_api_token(self.massive_api_key)

    @property
    def clean_finnhub_api_key(self) -> Optional[str]:
        return sanitize_api_token(self.finnhub_api_key)

    @property
    def resolved_gemini_model(self) -> str:
        raw = (self.gemini_model or "gemini-3.5-flash-lite").strip()
        return DEPRECATED_GEMINI_MODEL_MAP.get(raw.lower(), raw)

    @property
    def gemini_configured(self) -> bool:
        return bool(self.clean_gemini_api_key)

    @property
    def openai_configured(self) -> bool:
        # NEWSEDGE AI is locked to Google Gemini only; OpenAI is permanently disabled.
        return False

    @property
    def benzinga_configured(self) -> bool:
        return bool(sanitize_api_token(self.benzinga_api_key))

    @property
    def finnhub_configured(self) -> bool:
        return bool(self.clean_finnhub_api_key)

    @property
    def massive_configured(self) -> bool:
        return bool(self.clean_massive_api_key)

    @property
    def effective_gemini_rpm(self) -> int:
        if self.gemini_rpm_limit is not None and self.gemini_rpm_limit > 0:
            return self.gemini_rpm_limit
        defaults = GEMINI_FREE_TIER_LIMITS.get(self.resolved_gemini_model, {})
        return defaults.get("rpm", 5)

    @property
    def effective_gemini_rpd(self) -> int:
        if self.gemini_rpd_limit is not None and self.gemini_rpd_limit > 0:
            return self.gemini_rpd_limit
        defaults = GEMINI_FREE_TIER_LIMITS.get(self.resolved_gemini_model, {})
        return defaults.get("rpd", 20)

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
