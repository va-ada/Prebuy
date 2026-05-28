"""Config loading from environment variables.

Fails fast at startup if required secrets are missing. Never logs secret values —
only whether they are set.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


class ConfigError(RuntimeError):
    """Raised when required configuration is missing or invalid."""


@dataclass(frozen=True)
class Config:
    gemini_api_key: str
    app_password: str
    db_path: str
    llm_model_reasoning: str
    llm_model_fast: str
    llm_max_calls_per_session: int
    ntfy_topic: str
    ntfy_server: str
    log_level: str
    debug_page_enabled: bool


_REQUIRED = ("GEMINI_API_KEY", "APP_PASSWORD", "NTFY_TOPIC")


def _load_env_file() -> None:
    env_file = Path.cwd() / ".env"
    if env_file.exists():
        load_dotenv(env_file)


def get_config() -> Config:
    _load_env_file()
    missing = [k for k in _REQUIRED if not os.getenv(k)]
    if missing:
        raise ConfigError(
            f"missing required env vars: {', '.join(missing)} (set via .env or environment)"
        )
    return Config(
        gemini_api_key=os.environ["GEMINI_API_KEY"],
        app_password=os.environ["APP_PASSWORD"],
        db_path=os.getenv("DB_PATH", "/data/prebuy.db"),
        llm_model_reasoning=os.getenv("LLM_MODEL_REASONING", "gemini-2.5-flash"),
        llm_model_fast=os.getenv("LLM_MODEL_FAST", "gemini-2.5-flash"),
        llm_max_calls_per_session=int(os.getenv("LLM_MAX_CALLS_PER_SESSION", "200")),
        ntfy_topic=os.environ["NTFY_TOPIC"],
        ntfy_server=os.getenv("NTFY_SERVER", "https://ntfy.sh"),
        log_level=os.getenv("LOG_LEVEL", "INFO"),
        debug_page_enabled=os.getenv("DEBUG_PAGE_ENABLED", "false").lower() == "true",
    )
