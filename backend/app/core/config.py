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
        env_ignore_empty=True,  # "GITHUB_WEBHOOK_SECRET=" in .env means unset, not ""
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

    # --- GitHub (Phase 3). SecretStr hides values from logs/repr. ---
    github_api_url: str = "https://api.github.com"
    github_app_id: str | None = None
    github_app_slug: str | None = None  # used to build the "Install app" link
    # PEM text, or a path to the .pem file downloaded from the GitHub App settings page.
    github_app_private_key: SecretStr | None = None
    github_app_private_key_path: str | None = None
    github_webhook_secret: SecretStr | None = None
    github_client_id: str | None = None  # OAuth: from the same GitHub App
    github_client_secret: SecretStr | None = None
    # Optional read-only token for reviewing PUBLIC repos before the App is set up.
    github_token: SecretStr | None = None
    frontend_url: str = "http://localhost:3000"
    public_api_url: str = "http://localhost:8000"  # where GitHub redirects after OAuth

    # --- Worker (Phase 3) ---
    celery_task_always_eager: bool = False  # tests run tasks inline
    max_pr_files: int = Field(default=60, ge=1, le=300)
    max_file_bytes: int = Field(default=200_000, ge=1_000)

    # --- Static scanners (Phase 4) ---
    # auto: Docker sandbox if Docker is reachable, else a restricted local subprocess.
    scanner_mode: Literal["auto", "docker", "local", "off"] = "auto"
    scanner_image: str = "devguard-scanner:1"
    scanner_timeout_seconds: int = Field(default=180, ge=10, le=900)

    # --- AI (Phase 5) ---
    gemini_api_key: SecretStr | None = None
    # Pin a stable model id (not a "-latest" alias) so reviews don't change behaviour silently.
    gemini_model: str = "gemini-3.7-flash"
    llm_temperature: float = Field(default=0.1, ge=0, le=1)
    agent_max_code_chars: int = Field(default=60_000, ge=5_000)  # per agent prompt

    # --- Hardening (Phase 9) ---
    rate_limit_enabled: bool = True
    # Number of reverse proxies in front of the API that append to X-Forwarded-For (Nginx: 1).
    # 0 = use the socket address and ignore X-Forwarded-For (it can be forged).
    trusted_proxy_hops: int = Field(default=0, ge=0, le=5)

    # --- RAG (Phase 7) ---
    rag_enabled: bool = True
    # Gemini embeddings when a key is set, otherwise a local hashing embedder (labelled).
    embedding_model: str = "gemini-embedding-001"
    rag_top_k: int = Field(default=3, ge=1, le=10)
    # MCP server (read-only tools for AI assistants); acts as this DevGuard user.
    mcp_user_email: str | None = None

    @property
    def github_app_configured(self) -> bool:
        return bool(
            self.github_app_id and (self.github_app_private_key or self.github_app_private_key_path)
        )

    @property
    def github_oauth_configured(self) -> bool:
        return bool(self.github_client_id and self.github_client_secret)

    def github_private_key_pem(self) -> str | None:
        if self.github_app_private_key:
            # .env files can't hold newlines easily, so "\n" escapes are accepted too.
            return self.github_app_private_key.get_secret_value().replace("\\n", "\n")
        if self.github_app_private_key_path:
            with open(self.github_app_private_key_path, encoding="utf-8") as fh:
                return fh.read()
        return None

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
