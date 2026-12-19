"""Application settings.

Every value comes from environment variables (or a local .env file in development).
Nothing secret is ever hard-coded here: the defaults below are only safe local values.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_SECRET_KEY = "change-me-in-dotenv"  # noqa: S105  placeholder, refused in production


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
    db_echo: bool = False

    # --- Auth (Phase 2) ---
    secret_key: SecretStr = SecretStr(DEFAULT_SECRET_KEY)
    jwt_algorithm: Literal["HS256"] = "HS256"
    access_token_expire_minutes: int = Field(default=60, ge=5, le=60 * 24)
    allow_password_signup: bool = True  # local email/password accounts; GitHub OAuth in Phase 3

    # --- Secrets for later phases (SecretStr hides them from logs/repr) ---
    gemini_api_key: SecretStr | None = None
    github_app_id: str | None = None
    github_webhook_secret: SecretStr | None = None

    @property
    def sqlalchemy_database_url(self) -> str:
        """Same URL, but telling SQLAlchemy to use the psycopg 3 driver."""
        url = self.database_url
        for prefix in ("postgresql+psycopg://", "postgresql://", "postgres://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix) :]
        return url

    @model_validator(mode="after")
    def _refuse_weak_secret_in_production(self) -> "Settings":
        key = self.secret_key.get_secret_value()
        if self.environment == "production" and (key == DEFAULT_SECRET_KEY or len(key) < 32):
            raise ValueError("SECRET_KEY must be set to a random value of 32+ characters")
        return self


@lru_cache
def get_settings() -> Settings:
    """Return one cached Settings object for the whole process."""
    return Settings()
