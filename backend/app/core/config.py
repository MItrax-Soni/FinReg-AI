from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(REPO_ROOT / ".env"), env_file_encoding="utf-8", extra="ignore")

    app_name: str = "FinReg AI"
    environment: str = "development"  # development | production | test
    database_url: str = f"sqlite:///{(REPO_ROOT / 'data' / 'finreg.db').as_posix()}"
    jwt_secret: str = Field(default_factory=lambda: secrets.token_urlsafe(48))
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 480
    cookie_secure: bool = False
    cookie_name: str = "finreg_session"
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000"]
    upload_dir: Path = REPO_ROOT / "data" / "uploads"
    report_dir: Path = REPO_ROOT / "data" / "reports"
    max_upload_mb: int = 20
    login_max_failures: int = 5
    login_lockout_minutes: int = 15
    rate_limit_per_minute: int = 240
    copilot_rate_limit_per_minute: int = 20
    scheduler_enabled: bool = True
    feed_sync_interval_minutes: int = 360
    deadline_scan_interval_minutes: int = 60
    service_token: str | None = None  # used by n8n to call integration endpoints
    n8n_webhook_url: str | None = None
    build_index_on_startup: bool = True

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split(cls, v):
        if isinstance(v, str):
            return [x.strip() for x in v.split(",") if x.strip()]
        return v

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith("postgresql")


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if s.environment == "production" and len(s.jwt_secret) < 32:
        raise RuntimeError("JWT_SECRET must be set to a strong value in production")
    s.upload_dir.mkdir(parents=True, exist_ok=True)
    s.report_dir.mkdir(parents=True, exist_ok=True)
    return s
