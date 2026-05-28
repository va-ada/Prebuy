"""SQLite connection + migration runner.

Connections are opened with WAL journal mode (concurrent reads while one writer)
and foreign-key enforcement on. The schema is idempotent (CREATE IF NOT EXISTS)
so init_db() can be called on every container start.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

_SCHEMA_PATH = Path(__file__).parent / "schema.sql"


def get_connection(db_path: str) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_db(db_path: str) -> None:
    """Run the schema. Safe to call repeatedly — every statement is IF NOT EXISTS."""
    conn = get_connection(db_path)
    try:
        conn.executescript(_SCHEMA_PATH.read_text())
    finally:
        conn.close()
