"""Pass 1 (synthetic) tests for app.llm.client — uses a fake genai client so no
network is touched. Pass 2 (live API call) is in tests/test_llm_live.py and is
skipped unless RUN_LIVE_LLM=1 and a real GEMINI_API_KEY is set."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.llm.client import Gemini, LLMError
from app.llm.cost import CostTracker
from app.llm.schemas import ClassificationResponse, ProbeQuestions


class _FakeUsage(SimpleNamespace):
    pass


class _FakeResponse(SimpleNamespace):
    pass


class _FakeModels:
    """Mimics genai.Client.models."""

    def __init__(self, scripted_responses: list[Any]):
        self._scripted = list(scripted_responses)
        self.calls: list[dict[str, Any]] = []

    def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
        self.calls.append({"model": model, "contents": contents, "config": config})
        item = self._scripted.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class _FakeClient:
    def __init__(self, scripted_responses: list[Any]):
        self.models = _FakeModels(scripted_responses)


def _ok_response(*, parsed: Any = None, text: str = "", in_tok: int = 100, out_tok: int = 50) -> _FakeResponse:
    return _FakeResponse(
        parsed=parsed,
        text=text,
        usage_metadata=_FakeUsage(prompt_token_count=in_tok, candidates_token_count=out_tok),
    )


# --------------------------------------------------------------- raw text --
def test_generate_returns_raw_text_when_no_schema():
    fake = _FakeClient([_ok_response(text="hello prebuy", in_tok=20, out_tok=5)])
    g = Gemini(client=fake)
    out = g.generate("say hi")
    assert out == "hello prebuy"
    assert g.cost.total_input_tokens == 20
    assert g.cost.total_output_tokens == 5


# ------------------------------------------------------------- structured --
def test_generate_parses_into_pydantic():
    parsed = ProbeQuestions(
        questions=["q1?", "q2?", "q3?"],
        category="phone",
        reasoning="profile shows working phone",
    )
    fake = _FakeClient([_ok_response(parsed=parsed)])
    g = Gemini(client=fake)
    out = g.generate("probe me", model="reasoning", response_schema=ProbeQuestions)
    assert isinstance(out, ProbeQuestions)
    assert out.questions == ["q1?", "q2?", "q3?"]


def test_generate_falls_back_to_json_parsing_if_parsed_missing():
    raw = '{"questions":["a?","b?","c?"],"category":"books","reasoning":"missing"}'
    fake = _FakeClient([_ok_response(text=raw)])
    g = Gemini(client=fake)
    out = g.generate("probe", response_schema=ProbeQuestions)
    assert isinstance(out, ProbeQuestions)
    assert out.category == "books"


def test_generate_raises_when_no_parsed_and_no_text():
    fake = _FakeClient([_ok_response()])
    g = Gemini(client=fake)
    with pytest.raises(LLMError):
        g.generate("probe", response_schema=ProbeQuestions)


# ---------------------------------------------------------- classification --
def test_classification_response_alias_round_trip():
    raw = (
        '{"class":"want","confidence":0.82,"reasoning":"current works",'
        '"flags":["justification_mismatch"],"recommendation":"wait"}'
    )
    fake = _FakeClient([_ok_response(text=raw)])
    g = Gemini(client=fake)
    out = g.generate("classify", response_schema=ClassificationResponse)
    assert isinstance(out, ClassificationResponse)
    assert out.class_ == "want"
    assert out.confidence == pytest.approx(0.82)
    assert "justification_mismatch" in out.flags


# ---------------------------------------------------- model + config wired --
def test_model_routing_fast_vs_reasoning():
    fake = _FakeClient([_ok_response(text="x"), _ok_response(text="y")])
    g = Gemini(client=fake, model_reasoning="gemini-pro-X", model_fast="gemini-flash-Y")
    g.generate("a", model="fast")
    g.generate("b", model="reasoning")
    assert fake.models.calls[0]["model"] == "gemini-flash-Y"
    assert fake.models.calls[1]["model"] == "gemini-pro-X"


def test_response_schema_attaches_to_config():
    parsed = ProbeQuestions(questions=["q1?", "q2?", "q3?"], category="x", reasoning="r")
    fake = _FakeClient([_ok_response(parsed=parsed)])
    g = Gemini(client=fake)
    g.generate("probe", response_schema=ProbeQuestions)
    cfg = fake.models.calls[0]["config"]
    assert cfg.response_mime_type == "application/json"
    assert cfg.response_schema is ProbeQuestions


def test_system_instruction_default_and_override():
    fake = _FakeClient([_ok_response(text="x"), _ok_response(text="y")])
    g = Gemini(client=fake)
    g.generate("a")
    g.generate("b", system_instruction="override sys")
    assert "prebuy" in fake.models.calls[0]["config"].system_instruction
    assert fake.models.calls[1]["config"].system_instruction == "override sys"


# ------------------------------------------------------------- retry behaviour --
def test_retry_on_server_error_then_succeeds():
    pytest.importorskip("google.genai.errors")
    from google.genai import errors as gerrs

    err = gerrs.ServerError(503, {"error": {"code": 503, "message": "server"}})  # type: ignore[arg-type]
    fake = _FakeClient([err, _ok_response(text="finally")])
    g = Gemini(client=fake)
    out = g.generate("x")
    assert out == "finally"
    assert len(fake.models.calls) == 2


def test_client_error_4xx_not_retried():
    pytest.importorskip("google.genai.errors")
    from google.genai import errors as gerrs

    err = gerrs.ClientError(400, {"error": {"code": 400, "message": "bad"}})  # type: ignore[arg-type]
    fake = _FakeClient([err])  # only one — no retry
    g = Gemini(client=fake)
    with pytest.raises(gerrs.ClientError):
        g.generate("x")
    assert len(fake.models.calls) == 1


def test_retry_on_rate_limit_429_then_succeeds():
    pytest.importorskip("google.genai.errors")
    from google.genai import errors as gerrs

    err = gerrs.ClientError(429, {"error": {"code": 429, "message": "rate limited"}})  # type: ignore[arg-type]
    fake = _FakeClient([err, _ok_response(text="recovered")])
    g = Gemini(client=fake)
    out = g.generate("x")
    assert out == "recovered"
    assert len(fake.models.calls) == 2


def test_reasoning_falls_back_to_fast_when_model_unavailable():
    pytest.importorskip("google.genai.errors")
    from google.genai import errors as gerrs

    # gemini-2.5-pro is unavailable on free tier (404) — wrapper retries once on fast.
    err = gerrs.ClientError(404, {"error": {"code": 404, "message": "model not found"}})  # type: ignore[arg-type]
    fake = _FakeClient([err, _ok_response(text="from flash")])
    g = Gemini(client=fake, model_reasoning="gemini-2.5-pro", model_fast="gemini-2.5-flash")
    out = g.generate("classify this", model="reasoning")
    assert out == "from flash"
    assert len(fake.models.calls) == 2
    assert fake.models.calls[0]["model"] == "gemini-2.5-pro"
    assert fake.models.calls[1]["model"] == "gemini-2.5-flash"


def test_call_cap_raises_cost_budget_exceeded():
    from app.llm.cost import CostBudgetExceeded, CostTracker

    fake = _FakeClient([_ok_response(text="one")])  # only one call ever reaches the API
    g = Gemini(client=fake, cost_tracker=CostTracker(max_calls=1))
    assert g.generate("first") == "one"          # call #1 succeeds (calls -> 1)
    with pytest.raises(CostBudgetExceeded):
        g.generate("second")                      # cap hit: blocked before the API call
    assert len(fake.models.calls) == 1


# -------------------------------------------------------------- cost tracker --
def test_cost_tracker_accumulates_across_models():
    fake = _FakeClient([
        _ok_response(text="a", in_tok=100, out_tok=20),
        _ok_response(text="b", in_tok=200, out_tok=50),
    ])
    tracker = CostTracker()
    g = Gemini(client=fake, cost_tracker=tracker,
               model_reasoning="gemini-2.5-pro", model_fast="gemini-2.5-flash")
    g.generate("x", model="flash" if False else "fast")  # explicit fast
    g.generate("y", model="reasoning")
    assert tracker.calls == 2
    assert tracker.total_input_tokens == 300
    assert tracker.total_output_tokens == 70
    assert tracker.by_model["gemini-2.5-flash"]["calls"] == 1
    assert tracker.by_model["gemini-2.5-pro"]["calls"] == 1
    assert tracker.estimated_usd > 0


# ---------------------------------------------------------- prompt rendering --
def test_render_prompt_substitutes_placeholders():
    g = Gemini(client=_FakeClient([]))
    rendered = g.render_prompt(
        "classify",
        profile_snapshot_json="{}",
        item="shoes",
        category="shoes_sports",
        probes_json="[]",
        stated_justification="they're worn out",
        talk_patterns_json="[]",
    )
    assert "shoes" in rendered
    assert "worn out" in rendered
    assert "shoes_sports" in rendered
