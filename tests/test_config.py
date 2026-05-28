"""Pass 1 (synthetic) tests for app.config — env loading and missing-key errors."""
from __future__ import annotations

import pytest

from app import config as config_module


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch, tmp_path):
    for key in (
        "GEMINI_API_KEY",
        "APP_PASSWORD",
        "NTFY_TOPIC",
        "NTFY_SERVER",
        "DB_PATH",
        "LLM_MODEL_REASONING",
        "LLM_MODEL_FAST",
        "LLM_MAX_CALLS_PER_SESSION",
        "LOG_LEVEL",
        "DEBUG_PAGE_ENABLED",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(tmp_path)
    yield


def test_missing_required_keys_raises():
    with pytest.raises(config_module.ConfigError) as exc:
        config_module.get_config()
    msg = str(exc.value)
    assert "GEMINI_API_KEY" in msg
    assert "APP_PASSWORD" in msg
    assert "NTFY_TOPIC" in msg


def test_only_required_present(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k1")
    monkeypatch.setenv("APP_PASSWORD", "p1")
    monkeypatch.setenv("NTFY_TOPIC", "t1")
    cfg = config_module.get_config()
    assert cfg.gemini_api_key == "k1"
    assert cfg.app_password == "p1"
    assert cfg.ntfy_topic == "t1"
    assert cfg.db_path == "/data/prebuy.db"
    assert cfg.llm_model_reasoning == "gemini-2.5-flash"
    assert cfg.llm_model_fast == "gemini-2.5-flash"
    assert cfg.llm_max_calls_per_session == 200
    assert cfg.ntfy_server == "https://ntfy.sh"
    assert cfg.log_level == "INFO"
    assert cfg.debug_page_enabled is False


def test_overrides_via_env(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k2")
    monkeypatch.setenv("APP_PASSWORD", "p2")
    monkeypatch.setenv("NTFY_TOPIC", "t2")
    monkeypatch.setenv("DB_PATH", "/custom/db.sqlite")
    monkeypatch.setenv("LLM_MODEL_REASONING", "gemini-x-pro")
    monkeypatch.setenv("DEBUG_PAGE_ENABLED", "TRUE")
    cfg = config_module.get_config()
    assert cfg.db_path == "/custom/db.sqlite"
    assert cfg.llm_model_reasoning == "gemini-x-pro"
    assert cfg.debug_page_enabled is True


def test_dotenv_file_loaded(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "GEMINI_API_KEY=from_dotenv\nAPP_PASSWORD=from_dotenv\nNTFY_TOPIC=from_dotenv\n"
    )
    cfg = config_module.get_config()
    assert cfg.gemini_api_key == "from_dotenv"
    assert cfg.app_password == "from_dotenv"
    assert cfg.ntfy_topic == "from_dotenv"


def test_unicode_values_survive(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k-ünïcødé-✓")
    monkeypatch.setenv("APP_PASSWORD", "पासवर्ड-123")
    monkeypatch.setenv("NTFY_TOPIC", "topic-測試")
    cfg = config_module.get_config()
    assert cfg.gemini_api_key == "k-ünïcødé-✓"
    assert cfg.app_password == "पासवर्ड-123"
    assert cfg.ntfy_topic == "topic-測試"
