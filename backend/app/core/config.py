"""Environment-based settings. Fail fast on unsafe production configuration."""

from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Deliberately recognisable development default; production refuses to start with it.
DEV_SECRET_KEY = "dev-only-insecure-secret-key-do-not-use-in-production"  # noqa: S105
_INSECURE_SECRETS = {"", "change-me", "changeme", "secret", DEV_SECRET_KEY}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    database_url: str = (
        "postgresql+psycopg://complianceping:complianceping@localhost:5432/complianceping"
    )
    # Signs CSRF tokens. Never log it, never commit a real value.
    secret_key: SecretStr = SecretStr(DEV_SECRET_KEY)
    default_timezone: str = "Asia/Kolkata"
    log_level: str = "INFO"
    # Built React app to serve. Defaults to <repo>/frontend/dist when that folder exists.
    frontend_dist_dir: Path | None = None

    # Sessions: idle timeout and hard (absolute) lifetime.
    session_idle_timeout_minutes: int = 480
    session_absolute_timeout_days: int = 7
    # Defaults to True in production, False elsewhere (plain-http local development).
    cookie_secure: bool | None = None

    # Login rate limiting (failures counted within the window).
    login_window_minutes: int = 15
    login_max_failures_per_account_ip: int = 5
    login_max_failures_per_ip: int = 30

    # Storage
    storage_driver: Literal["local", "r2"] = "local"
    local_storage_path: Path = Path("./storage")
    r2_account_id: str | None = None
    r2_access_key_id: str | None = None
    r2_secret_access_key: SecretStr | None = None
    r2_bucket_name: str | None = None
    r2_public_url: str | None = None

    # Email
    email_provider: Literal["console", "smtp", "resend", "sendgrid", "test"] = "test"
    email_from: str = "CompliancePing <no-reply@complianceping.local>"
    smtp_host: str | None = None
    smtp_port: int | None = None
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_use_tls: bool = True
    resend_api_key: SecretStr | None = None
    sendgrid_api_key: SecretStr | None = None
    # Test mode: redirects all outgoing mail to this address (enabled by default when provider=test)
    test_email_recipient: str = "test@complianceping.local"

    @field_validator("database_url")
    @classmethod
    def _normalise_database_url(cls, value: str) -> str:
        # Hosting platforms usually hand out "postgres://" or "postgresql://" URLs.
        # SQLAlchemy needs the driver named explicitly (we use psycopg 3).
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+psycopg://" + value[len(prefix) :]
        return value

    @field_validator("default_timezone")
    @classmethod
    def _validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            # ZoneInfoNotFoundError is a KeyError, which pydantic would not turn into a
            # clean validation error, so convert it explicitly.
            raise ValueError(f"unknown IANA timezone: {value!r}") from exc
        return value

    @model_validator(mode="after")
    def _require_strong_secret_in_production(self) -> "Settings":
        if self.app_env == "production":
            secret = self.secret_key.get_secret_value()
            if len(secret) < 32 or secret.lower() in _INSECURE_SECRETS:
                raise ValueError("SECRET_KEY must be at least 32 random characters in production")
            if self.storage_driver == "r2":
                if not self.r2_account_id or not self.r2_access_key_id:
                    raise ValueError("R2 credentials required in production when using R2 storage")
                if not self.r2_secret_access_key or not self.r2_bucket_name:
                    raise ValueError(
                        "R2 bucket and secret required in production when using R2 storage"
                    )
        return self

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def cookie_secure_effective(self) -> bool:
        return self.is_production if self.cookie_secure is None else self.cookie_secure


@lru_cache
def get_settings() -> Settings:
    return Settings()
