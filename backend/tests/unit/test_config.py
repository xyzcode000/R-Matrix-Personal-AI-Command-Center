from __future__ import annotations

import pytest

from app.core.config import Settings

VALID_SECRET = "unit-test-secret-key-that-is-long-enough-123"
VALID_DATABASE_URL = "sqlite:///./data/test_r_matrix.db"


@pytest.fixture(autouse=True)
def _clear_settings_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep ambient environment variables from leaking into these tests."""
    for name in (
        "APP_ENV",
        "APP_PORT",
        "SECRET_KEY",
        "DATABASE_URL",
        "ALLOWED_ORIGINS",
        "OWNER_TIMEZONE",
        "MAX_FILE_SIZE_MB",
    ):
        monkeypatch.delenv(name, raising=False)


def _settings(**overrides) -> Settings:
    values = {"secret_key": VALID_SECRET, "database_url": VALID_DATABASE_URL}
    values.update(overrides)
    # _env_file=None ignores backend/.env so only the given values apply.
    return Settings(_env_file=None, **values)


def test_settings_load_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SECRET_KEY", VALID_SECRET)
    monkeypatch.setenv("DATABASE_URL", VALID_DATABASE_URL)
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("APP_PORT", "8123")
    monkeypatch.setenv("ALLOWED_ORIGINS", "http://localhost:3000, http://127.0.0.1:5173")
    monkeypatch.setenv("MAX_FILE_SIZE_MB", "25")

    settings = Settings(_env_file=None)

    assert settings.secret_key == VALID_SECRET
    assert settings.database_url == VALID_DATABASE_URL
    assert settings.app_env == "staging"
    assert settings.app_port == 8123
    assert settings.allowed_origins == ["http://localhost:3000", "http://127.0.0.1:5173"]
    assert settings.max_file_size_mb == 25


def test_defaults_are_applied() -> None:
    settings = _settings()

    assert settings.app_env == "development"
    assert settings.app_host == "127.0.0.1"
    assert settings.app_port == 8000
    assert settings.owner_timezone == "Asia/Kolkata"
    assert settings.smtp_port == 587
    assert settings.max_upload_pages == 500


def test_missing_secret_key_raises_value_error() -> None:
    # A missing required field is rejected by pydantic before the validator runs,
    # and the message still names the field and says it is required.
    with pytest.raises(ValueError) as excinfo:
        Settings(_env_file=None, database_url=VALID_DATABASE_URL)

    message = str(excinfo.value).lower()
    assert "secret_key" in message
    assert "required" in message


def test_short_secret_key_raises_value_error() -> None:
    with pytest.raises(ValueError) as excinfo:
        _settings(secret_key="too-short")

    assert "at least 32 characters" in str(excinfo.value)


def test_missing_database_url_raises_value_error() -> None:
    with pytest.raises(ValueError) as excinfo:
        Settings(_env_file=None, secret_key=VALID_SECRET)

    message = str(excinfo.value).lower()
    assert "database_url" in message
    assert "required" in message


def test_empty_secret_key_raises_value_error() -> None:
    with pytest.raises(ValueError) as excinfo:
        _settings(secret_key="")

    assert "SECRET_KEY is required" in str(excinfo.value)
