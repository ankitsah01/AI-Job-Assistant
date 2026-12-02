import os
from pathlib import Path
from typing import List

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _find_env_file() -> str:
    candidates = [
        Path(".env"),
        Path("..") / ".env",
        Path(__file__).resolve().parents[2] / ".env",
    ]
    for path in candidates:
        if path.exists():
            return str(path)
    return ".env"


def _normalize_database_url(url: str) -> str:
    """Ensure Postgres URLs use the installed psycopg v3 SQLAlchemy driver."""
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=_find_env_file(),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application
    app_name: str = "AI Job Application Agent"
    app_env: str = "development"
    backend_host: str = "0.0.0.0"
    backend_port: int = 8000
    frontend_url: str = "http://localhost:5173"
    cors_origins: str = "http://localhost:5173"

    # Database
    database_url: str = "sqlite:///./ai_job_agent.db"

    # Authentication (Single-user owner login)
    owner_email: str = "ankitraj727706@gmail.com"
    owner_password_hash: str = ""
    jwt_secret_key: str = "dev-only-insecure-secret-change-in-production"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 1440
    cookie_secure: bool = False
    auth_cookie_name: str = "job_agent_session"

    # Token encryption (Fernet base64 key)
    token_encryption_key: str = ""

    # Google Gmail OAuth 2.0
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/gmail/callback"

    # AI Provider
    ai_provider: str = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"

    # Job Discovery APIs
    adzuna_app_id: str = ""
    adzuna_app_key: str = ""
    jooble_api_key: str = ""
    jsearch_rapidapi_key: str = ""

    # Safety & Sending Controls
    gmail_send_enabled: bool = True
    daily_send_limit: int = 10
    company_cooldown_days: int = 30
    min_send_delay_seconds: int = 45
    max_send_delay_seconds: int = 120
    storage_dir: str = "./storage"
    max_resume_size_mb: int = 5
    enable_background_scheduler: bool = True
    gmail_poll_interval_minutes: int = 30

    @model_validator(mode="after")
    def _configure_runtime_environment(self) -> "Settings":
        is_vercel = os.getenv("VERCEL") == "1" or bool(os.getenv("VERCEL_ENV"))

        # Pick up Neon/Vercel Postgres URL if DATABASE_URL wasn't explicitly set
        if self.database_url == "sqlite:///./ai_job_agent.db":
            pg_url = os.getenv("POSTGRES_URL") or os.getenv("DATABASE_URL")
            if pg_url:
                self.database_url = pg_url
            elif is_vercel:
                self.database_url = "sqlite:////tmp/ai_job_agent.db"
        self.database_url = _normalize_database_url(self.database_url)

        if is_vercel:
            if self.storage_dir == "./storage":
                self.storage_dir = "/tmp/storage"
            self.enable_background_scheduler = False
            if "COOKIE_SECURE" not in os.environ:
                self.cookie_secure = True

            prod_host = os.getenv("VERCEL_PROJECT_PRODUCTION_URL") or os.getenv("VERCEL_URL")
            if prod_host:
                prod_origin = f"https://{prod_host}"
                if self.frontend_url == "http://localhost:5173":
                    self.frontend_url = prod_origin
                if self.google_redirect_uri == "http://localhost:8000/api/gmail/callback":
                    self.google_redirect_uri = f"{prod_origin}/api/gmail/callback"
        return self

    @property
    def cors_origins_list(self) -> List[str]:
        origins = [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]
        for env_key in ("VERCEL_URL", "VERCEL_PROJECT_PRODUCTION_URL"):
            host = os.getenv(env_key)
            if host:
                origin = f"https://{host}"
                if origin not in origins:
                    origins.append(origin)
        if self.frontend_url and self.frontend_url not in origins:
            origins.append(self.frontend_url)
        return origins

    @property
    def resumes_dir(self) -> Path:
        path = Path(self.storage_dir) / "resumes"
        path.mkdir(parents=True, exist_ok=True)
        return path


settings = Settings()
