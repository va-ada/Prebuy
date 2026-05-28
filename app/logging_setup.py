"""Structured JSON logging to stdout.

Never logs secret values or LLM prompt content. One JSON object per line so container
logs can be grepped or piped to anything.
"""
from __future__ import annotations

import json
import logging
import os
import sys
from datetime import UTC, datetime

_SECRET_KEYS = {
    "gemini_api_key",
    "app_password",
    "ntfy_topic",
    "api_key",
    "password",
    "token",
    "secret",
}

_STDLIB_LOGRECORD_ATTRS = {
    "args", "msg", "levelname", "levelno", "name", "pathname",
    "filename", "module", "exc_info", "exc_text", "stack_info",
    "lineno", "funcName", "created", "msecs", "relativeCreated",
    "thread", "threadName", "processName", "process", "message",
    "asctime", "taskName",
}


def _redact(value: object) -> object:
    if isinstance(value, dict):
        return {k: ("***" if k.lower() in _SECRET_KEYS else _redact(v)) for k, v in value.items()}
    return value


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for k, v in record.__dict__.items():
            if k in payload or k.startswith("_") or k in _STDLIB_LOGRECORD_ATTRS:
                continue
            payload[k] = _redact(v)
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def setup_logging() -> None:
    level = os.getenv("LOG_LEVEL", "INFO").upper()
    root = logging.getLogger()
    if root.handlers:
        return  # already configured (streamlit reruns import the module fresh)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(_JsonFormatter())
    root.addHandler(handler)
    root.setLevel(level)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
