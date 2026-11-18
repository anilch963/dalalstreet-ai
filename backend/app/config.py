"""Application settings loaded from environment / .env via pydantic-settings."""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # backend/.env first, then repo-root .env (used by docker compose).
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "DalalStreet AI"
    version: str = "0.1.0"
    environment: Literal["dev", "test", "staging", "prod"] = "dev"
    log_level: str = "INFO"
    api_v1_prefix: str = "/api/v1"
    cors_origins: list[str] = ["http://localhost:5173"]

    database_url: str = "postgresql+asyncpg://dalal:dalal@localhost:5432/dalalstreet"
    redis_url: str = "redis://localhost:6379/0"

    openai_api_key: SecretStr | None = None
    openai_reasoning_model: str = "gpt-4o"
    openai_specialist_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-large"

    market_timezone: str = "Asia/Kolkata"
    health_check_timeout_s: float = 1.5


@lru_cache
def get_settings() -> Settings:
    return Settings()
