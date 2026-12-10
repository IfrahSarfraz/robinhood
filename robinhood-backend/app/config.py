"""Application settings. Everything comes from the environment / .env (never hardcoded)."""
from __future__ import annotations

import logging
import secrets
from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger("robinhood.config")
_EPHEMERAL_JWT_SECRET: str | None = None


class Settings(BaseSettings):
    """Typed settings loaded from environment variables or a local .env file."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    # Branding: rename in ONE place
    APP_NAME: str = "Robin Hood"
    ASSISTANT_NAME: str = "Little John"
    TAGLINE_UR: str = "بھروسہ مند مدد، اب سیدھا ضرورت مند تک"
    TAGLINE_ROMAN: str = "Bharosamand madad, ab seedha zarooratmand tak"
    TAGLINE_EN: str = "Trusted help, now straight to those in need"

    # Server
    DATABASE_URL: str = "sqlite+aiosqlite:///./robinhood.db"
    FRONTEND_ORIGINS: str = "http://localhost:5173"
    JWT_SECRET: SecretStr | None = None
    BOOTSTRAP_ADMIN_EMAIL: str = ""
    BOOTSTRAP_ADMIN_PASSWORD: SecretStr | None = None
    BOOTSTRAP_ADMIN_NAME: str = "Platform Admin"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 720
    LOG_LEVEL: str = "INFO"
    ENABLE_BACKGROUND_TASKS: bool = True

    # Demo
    DEMO_MODE: bool = False
    DEMO_ALLOW_LIVE_LLM: bool = False
    DEMO_PASSWORD: SecretStr = SecretStr("RobinHoodDemo#2026")

    # LLM
    LLM_PROVIDER: Literal["gemini", "mock", "openai_compatible"] = "gemini"
    GEMINI_API_KEY: SecretStr | None = None
    LLM_MODEL: str = ""
    LLM_BASE_URL: str = ""
    LLM_API_KEY: SecretStr | None = None
    LLM_TIMEOUT_SECONDS: float = 20.0
    LLM_MAX_CALLS_PER_MINUTE: int = 12
    LLM_CACHE_TTL_SECONDS: int = 3600
    LLM_BACKOFF_BASE_SECONDS: float = 1.0
    LLM_REQUIRE_LIVE: bool = True

    # Limits / security
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_POST: str = "30/minute"
    MAX_IMAGE_BYTES: int = 5 * 1024 * 1024
    MAX_AUDIO_BYTES: int = 4 * 1024 * 1024
    MAX_TEXT_CHARS: int = 2000
    MAX_BODY_BYTES: int = 8 * 1024 * 1024

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.FRONTEND_ORIGINS.split(",") if o.strip()]

    @property
    def jwt_secret_value(self) -> str:
        """JWT signing secret. If unset, an ephemeral one is generated (tokens die on restart)."""
        global _EPHEMERAL_JWT_SECRET
        if self.JWT_SECRET and self.JWT_SECRET.get_secret_value():
            return self.JWT_SECRET.get_secret_value()
        if _EPHEMERAL_JWT_SECRET is None:
            _EPHEMERAL_JWT_SECRET = secrets.token_urlsafe(48)
            logger.warning("JWT_SECRET is not set; using an ephemeral secret for this process.")
        return _EPHEMERAL_JWT_SECRET


@lru_cache
def get_settings() -> Settings:
    return Settings()
