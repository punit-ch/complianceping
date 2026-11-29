import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_platform_style_database_urls_are_normalised_for_psycopg3() -> None:
    for raw in ("postgres://u:p@host:5432/db", "postgresql://u:p@host:5432/db"):
        settings = Settings(_env_file=None, database_url=raw)
        assert settings.database_url == "postgresql+psycopg://u:p@host:5432/db"


def test_explicit_driver_url_is_left_alone() -> None:
    url = "postgresql+psycopg://u:p@host/db"
    assert Settings(_env_file=None, database_url=url).database_url == url


@pytest.mark.parametrize("secret", ["", "change-me", "too-short"])
def test_production_rejects_missing_or_weak_secret_key(secret: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, app_env="production", secret_key=secret)


def test_production_accepts_long_secret_key() -> None:
    settings = Settings(_env_file=None, app_env="production", secret_key="x" * 40)
    assert settings.is_production


def test_development_does_not_require_secret_key() -> None:
    assert not Settings(_env_file=None, app_env="development").is_production


def test_default_timezone_is_india_and_invalid_zone_is_rejected() -> None:
    assert Settings(_env_file=None).default_timezone == "Asia/Kolkata"
    with pytest.raises(ValidationError):
        Settings(_env_file=None, default_timezone="Mars/Olympus_Mons")


def test_secret_key_is_masked_in_repr() -> None:
    settings = Settings(_env_file=None, secret_key="super-secret-value-123")
    assert "super-secret-value-123" not in repr(settings)


def test_production_refuses_the_development_default_secret() -> None:
    from app.core.config import DEV_SECRET_KEY

    with pytest.raises(ValidationError):
        Settings(_env_file=None, app_env="production", secret_key=DEV_SECRET_KEY)


def test_cookie_secure_defaults_follow_environment_and_can_be_overridden() -> None:
    assert Settings(_env_file=None, app_env="development").cookie_secure_effective is False
    assert Settings(
        _env_file=None, app_env="production", secret_key="x" * 40
    ).cookie_secure_effective
    assert Settings(_env_file=None, cookie_secure=True).cookie_secure_effective is True
