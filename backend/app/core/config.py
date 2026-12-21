from __future__ import annotations

from functools import lru_cache
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime configuration loaded from environment variables / .env."""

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

    # News providers (Benzinga primary, Finnhub secondary)
    benzinga_api_key: Optional[str] = None
    benzinga_rest_url: str = "https://api.benzinga.com/api/v2/news"
    benzinga_ws_url: str = "wss://api.benzinga.com/api/v1/news/stream"
    benzinga_poll_interval_seconds: int = 10

    finnhub_api_key: Optional[str] = None
    finnhub_rest_url: str = "https://finnhub.io/api/v1"
    finnhub_ws_url: str = "wss://ws.finnhub.io"
    finnhub_poll_interval_seconds: int = 15

    # Massive (formerly Polygon.io) market data
    massive_api_key: Optional[str] = None
    massive_base_url: str = "https://api.massive.com"
    massive_cache_ttl_seconds: int = 5

    # OpenAI catalyst extraction
    openai_api_key: Optional[str] = None
    openai_model: str = "gpt-4o"
    openai_timeout_seconds: float = 20.0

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
    def benzinga_configured(self) -> bool:
        return bool(self.benzinga_api_key and self.benzinga_api_key.strip())

    @property
    def finnhub_configured(self) -> bool:
        return bool(self.finnhub_api_key and self.finnhub_api_key.strip())

    @property
    def massive_configured(self) -> bool:
        return bool(self.massive_api_key and self.massive_api_key.strip())

    @property
    def openai_configured(self) -> bool:
        return bool(self.openai_api_key and self.openai_api_key.strip())

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
