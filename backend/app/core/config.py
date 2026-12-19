"""Application settings.

Every value comes from environment variables (or a local .env file in development).
Nothing secret is ever hard-coded here: the defaults below are only safe local values.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),  # works from backend/ or repo root
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- General ---
    app_name: str = "DevGuard AI"
    environment: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    api_prefix: str = "/api/v1"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    # --- Infrastructure ---
    # 127.0.0.1, not localhost: on Windows "localhost" tries IPv6 (::1) first and waits ~2s,
    # because docker-compose only publishes the ports on 127.0.0.1.
    database_url: str = "postgresql://devguard:devguard@127.0.0.1:5432/devguard"
    redis_url: str = "redis://127.0.0.1:6379/0"

    # --- Secrets (filled in later phases; SecretStr hides them from logs/repr) ---
    secret_key: SecretStr = SecretStr("change-me-in-dotenv")
    gemini_api_key: SecretStr | None = None
    github_app_id: str | None = None
    github_webhook_secret: SecretStr | None = None


@lru_cache
def get_settings() -> Settings:
    """Return one cached Settings object for the whole process."""
    return Settings()
