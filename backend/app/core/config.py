from __future__ import annotations

from functools import lru_cache
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Verified Google AI Studio Free-Tier Flash model limits (Dec 2026).
# NOTE: gemini-2.5-flash and gemini-3.7-flash are deprecated.
GEMINI_FREE_TIER_LIMITS: dict[str, dict[str, int]] = {
    "gemini-3.5-flash-lite": {"rpm": 15, "tpm": 250_000, "rpd": 500},
    "gemini-3.1-flash-lite": {"rpm": 15, "tpm": 250_000, "rpd": 500},
    "gemini-3.8-flash": {"rpm": 5, "tpm": 250_000, "rpd": 20},
}


class Settings(BaseSettings):
    """Typed runtime configuration — Free-First Architecture.

    Required for live AI analysis: GEMINI_API_KEY (Google AI Studio Free Tier).
    Optional (never required for startup): BENZINGA_API_KEY, FINNHUB_API_KEY,
    MASSIVE_API_KEY, OPENAI_API_KEY.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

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

    # Primary AI Provider — Google Gemini Free Tier
    ai_provider: str = "gemini"  # "gemini" (default free-tier) | "openai" (optional plugin)
    gemini_api_key: Optional[str] = None
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_timeout_seconds: float = 25.0
    gemini_max_batch_size: int = 5
    gemini_rpm_limit: Optional[int] = None
    gemini_tpm_limit: int = 250_000
    gemini_rpd_limit: Optional[int] = None
    ai_cache_ttl_seconds: int = 86_400

    # Optional Secondary AI Provider (NEVER auto-switched from Gemini)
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

    # Phase 2 Reserved: Discord webhook (never hardcoded)
    discord_webhook_url: Optional[str] = None

    @property
    def gemini_configured(self) -> bool:
        return bool(self.gemini_api_key and self.gemini_api_key.strip())

    @property
    def openai_configured(self) -> bool:
        return bool(self.openai_api_key and self.openai_api_key.strip())

    @property
    def benzinga_configured(self) -> bool:
        return bool(self.benzinga_api_key and self.benzinga_api_key.strip())

    @property
    def finnhub_configured(self) -> bool:
        return bool(self.finnhub_api_key and self.finnhub_api_key.strip())

    @property
    def massive_configured(self) -> bool:
        return bool(self.massive_api_key and self.massive_api_key.strip())

    @property
    def effective_gemini_rpm(self) -> int:
        if self.gemini_rpm_limit is not None and self.gemini_rpm_limit > 0:
            return self.gemini_rpm_limit
        defaults = GEMINI_FREE_TIER_LIMITS.get(self.gemini_model, {})
        return defaults.get("rpm", 5)

    @property
    def effective_gemini_rpd(self) -> int:
        if self.gemini_rpd_limit is not None and self.gemini_rpd_limit > 0:
            return self.gemini_rpd_limit
        defaults = GEMINI_FREE_TIER_LIMITS.get(self.gemini_model, {})
        return defaults.get("rpd", 20)

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
