"""Unit tests for core config and structured logging."""

from __future__ import annotations

import json
import logging

import pytest
from core.config import Settings
from core.logging import (
    configure_logging,
    get_correlation_id,
    get_logger,
    set_correlation_id,
)


def test_settings_load_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHIRO_ENV", "test")
    monkeypatch.setenv("CHIRO_POSTGRES_HOST", "db.example")
    monkeypatch.setenv("CHIRO_POSTGRES_PORT", "6543")
    monkeypatch.setenv("CHIRO_POSTGRES_USER", "u")
    monkeypatch.setenv("CHIRO_POSTGRES_PASSWORD", "p")
    monkeypatch.setenv("CHIRO_POSTGRES_DB", "d")

    settings = Settings()

    assert settings.env == "test"
    assert settings.postgres_port == 6543
    assert settings.database_url == "postgresql+asyncpg://u:p@db.example:6543/d"


def test_settings_defaults() -> None:
    settings = Settings()
    assert settings.env == "development"
    assert settings.postgres_port == 5432
    assert settings.database_url.startswith("postgresql+asyncpg://")


def test_api_key_hidden_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHIRO_LLM_API_KEY", "super-secret")
    settings = Settings()
    assert "super-secret" not in repr(settings)


def test_correlation_id_roundtrip() -> None:
    cid = set_correlation_id("abc123")
    assert cid == "abc123"
    assert get_correlation_id() == "abc123"

    generated = set_correlation_id()
    assert generated != "abc123"
    assert len(generated) == 32  # uuid4().hex


def test_structured_log_includes_correlation_id(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("INFO")
    set_correlation_id("trace-xyz")
    logger = get_logger("test.logger")

    logger.info("hello", extra={"custom_field": 42})

    captured = capsys.readouterr()
    line = captured.out.strip().splitlines()[-1]
    payload = json.loads(line)

    assert payload["message"] == "hello"
    assert payload["level"] == "INFO"
    assert payload["correlation_id"] == "trace-xyz"
    assert payload["custom_field"] == 42

    # reset root logging so other tests are unaffected
    logging.getLogger().handlers.clear()
