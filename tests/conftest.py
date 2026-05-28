"""Shared Pass-1 test fixtures.

The LLM is always mocked via `ScriptedClient` — a fake genai client that returns a
queued list of parsed-Pydantic responses in order and records every call. No network
is ever touched in the test suite (the live API check lives in scripts/smoke_live.py,
gated by RUN_LIVE_LLM).
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.db.repo import Repo
from app.flows.orchestrator import Orchestrator
from app.llm.client import Gemini

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


class ScriptedClient:
    """Stand-in for genai.Client: pops queued responses, records calls. Queue an
    Exception to simulate an API error on that call."""

    def __init__(self, responses: list[Any] | None = None):
        self._queue: list[Any] = list(responses or [])
        self.calls: list[dict[str, Any]] = []
        self.models = self  # so `client.models.generate_content(...)` works

    def queue(self, *parsed: Any) -> ScriptedClient:
        self._queue.extend(parsed)
        return self

    def generate_content(self, *, model: str, contents: Any, config: Any):
        self.calls.append({"model": model, "contents": contents})
        parsed = self._queue.pop(0)
        if isinstance(parsed, Exception):
            raise parsed
        return SimpleNamespace(
            parsed=parsed,
            text="",
            usage_metadata=SimpleNamespace(prompt_token_count=50, candidates_token_count=20),
        )


def make_llm(client: ScriptedClient) -> Gemini:
    # Both slots = flash so model-routing assertions and free-tier behaviour are simple.
    return Gemini(client=client, model_reasoning="gemini-2.5-flash", model_fast="gemini-2.5-flash")


@pytest.fixture
def repo(tmp_path) -> Repo:
    r = Repo(str(tmp_path / "test.db"))
    yield r
    r.close()


@pytest.fixture
def scripted_client() -> ScriptedClient:
    return ScriptedClient()


@pytest.fixture
def orch(repo: Repo, scripted_client: ScriptedClient) -> Orchestrator:
    return Orchestrator(repo=repo, llm=make_llm(scripted_client))
