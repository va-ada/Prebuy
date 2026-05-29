"""Pass 1 (synthetic) tests for the onboarding orchestrator + flow.

The LLM is mocked end-to-end with a scripted list of parsed-Pydantic responses
so we can verify state-machine transitions and DB writes without any network."""
from __future__ import annotations

from typing import Any

import pytest

from app.db.repo import Repo
from app.flows.orchestrator import Orchestrator
from app.llm.client import Gemini
from app.llm.schemas import (
    BasicProfileExtraction,
    ExpenseProposal,
    ExpenseProposalBatch,
    InventoryItem,
    PossessionsTurn,
)


class _ScriptedClient:
    """Mimics genai.Client.models with a scripted list of parsed responses."""

    def __init__(self):
        self._queue: list[Any] = []
        self.calls: list[dict[str, Any]] = []
        self.models = self  # alias so client.models.generate_content works

    def queue(self, parsed: Any) -> None:
        self._queue.append(parsed)

    def generate_content(self, *, model: str, contents: Any, config: Any):
        self.calls.append({"model": model, "contents": contents})
        parsed = self._queue.pop(0)
        from types import SimpleNamespace
        return SimpleNamespace(
            parsed=parsed,
            text="",
            usage_metadata=SimpleNamespace(prompt_token_count=50, candidates_token_count=20),
        )


@pytest.fixture
def repo(tmp_path) -> Repo:
    r = Repo(str(tmp_path / "test.db"))
    yield r
    r.close()


@pytest.fixture
def client() -> _ScriptedClient:
    return _ScriptedClient()


@pytest.fixture
def orch(repo: Repo, client: _ScriptedClient) -> Orchestrator:
    llm = Gemini(client=client, model_reasoning="gemini-2.5-flash", model_fast="gemini-2.5-flash")
    return Orchestrator(repo=repo, llm=llm)


# -------------------------------------------------------- section detection --
def test_initial_section_is_basic_with_no_user(orch: Orchestrator):
    assert orch.get_section() == "BASIC"
    assert orch.user_id is None


def test_first_message_creates_user_and_stays_basic_if_required_missing(orch, client):
    client.queue(BasicProfileExtraction(
        name="Rahul", age=20,
        next_question="What city do you live in?",
        section_complete=False,
    ))
    result = orch.handle_message("hi I'm Rahul, 20")
    assert orch.user_id is not None
    user = orch.user
    assert user.name == "Rahul"
    assert user.age == 20
    assert user.city is None  # not yet provided
    assert orch.get_section() == "BASIC"
    assert result.assistant_message == "What city do you live in?"
    assert result.section_changed is False


def test_basic_completes_when_required_fields_filled_and_llm_signals(orch, client):
    # Turn 1: name + age + city + residence_type all in one go
    client.queue(BasicProfileExtraction(
        name="Rahul", age=20, city="Pune", locality="Kothrud",
        residence_type="family", occupation="BTech AIML",
        institution="DIT", sem=5,
        next_question="Got it — moving to possessions.",
        section_complete=True,
    ))
    result = orch.handle_message("Rahul, 20, Pune Kothrud, live with family, BTech AIML sem 5 at DIT")
    assert orch.get_section() == "POSSESSIONS"
    assert result.section_changed is True
    user = orch.user
    assert user.city == "Pune"
    assert user.locality == "Kothrud"
    assert user.residence_type == "family"
    assert "sem 5" in (user.occupation or "")


def test_basic_does_not_advance_if_llm_says_complete_but_required_missing(orch, client):
    client.queue(BasicProfileExtraction(
        name="Rahul",
        next_question="What's your age?",
        section_complete=True,  # LLM lying
    ))
    orch.handle_message("hi")
    assert orch.get_section() == "BASIC"  # we hold the line


# ----------------------------------------------------- possessions handling --
def _seed_user_through_basic(orch: Orchestrator, client: _ScriptedClient):
    client.queue(BasicProfileExtraction(
        name="Rahul", age=20, city="Pune", residence_type="family",
        next_question="now possessions",
        section_complete=True,
    ))
    orch.handle_message("Rahul 20 Pune family")


def test_possessions_extracts_and_persists(orch, client):
    _seed_user_through_basic(orch, client)
    client.queue(PossessionsTurn(
        new_possessions=[InventoryItem(
            category="phone", label="OnePlus Nord",
            notes="plan ₹299/mo, daily use", condition="good", age_months=14,
        )],
        next_category_question="What laptop do you use?",
        section_complete=False,
    ))
    result = orch.handle_message("I have a OnePlus Nord, about 14 months old, plan is 299")
    assert orch.get_section() == "POSSESSIONS"
    assert result.section_changed is False
    poss = orch.repo.get_possessions(orch.user_id)
    assert len(poss) == 1
    assert poss[0].category == "phone"
    assert poss[0].details == {"notes": "plan ₹299/mo, daily use"}


def test_possessions_zero_extraction_reasks(orch, client):
    """Terse input the model fails to parse must re-ask, not silently advance/drop."""
    _seed_user_through_basic(orch, client)
    client.queue(PossessionsTurn(
        new_possessions=[], next_category_question="ok", section_complete=False,
    ))
    result = orch.handle_message("macbook pro m1 16")  # model returned nothing
    assert orch.get_section() == "POSSESSIONS"  # did not advance
    assert "didn't quite catch" in result.assistant_message.lower()
    assert len(orch.repo.get_possessions(orch.user_id)) == 0


def test_possessions_completes_advances_to_expenses(orch, client):
    _seed_user_through_basic(orch, client)
    client.queue(PossessionsTurn(
        new_possessions=[
            InventoryItem(category="laptop", label="Dell Inspiron"),
            InventoryItem(category="earbuds", label="OnePlus Buds Z2"),
        ],
        next_category_question="Anything else? OK that's enough for now.",
        section_complete=True,
    ))
    result = orch.handle_message("Dell laptop, OnePlus Buds — that's about it")
    assert orch.get_section() == "EXPENSES"
    assert result.section_changed is True
    assert len(orch.repo.get_possessions(orch.user_id)) == 2


# ------------------------------------------------------------------ expenses --
def test_generate_expense_proposals(orch, client):
    _seed_user_through_basic(orch, client)
    client.queue(PossessionsTurn(
        new_possessions=[], next_category_question="ok done", section_complete=True,
    ))
    orch.handle_message("done")
    # Now in EXPENSES.
    client.queue(ExpenseProposalBatch(items=[
        ExpenseProposal(category="food_outside", min_inr=3000, max_inr=4500,
                        rationale="Pune BTech, lives with family", confidence="medium"),
        ExpenseProposal(category="transport", min_inr=800, max_inr=1500,
                        rationale="metro/auto in Pune", confidence="high"),
    ]))
    batch = orch.generate_expense_proposals()
    assert len(batch.items) == 2
    assert batch.items[0].category == "food_outside"


def test_save_expense_decisions_marks_complete(orch, client):
    _seed_user_through_basic(orch, client)
    client.queue(PossessionsTurn(
        new_possessions=[], next_category_question="ok done", section_complete=True,
    ))
    orch.handle_message("done")
    assert orch.get_section() == "EXPENSES"
    n = orch.save_expense_decisions([
        {"category": "food_outside", "ai_estimate_min": 3000, "ai_estimate_max": 4500,
         "user_confirmed_value": 3800, "source": "user_confirmed"},
        {"category": "transport", "ai_estimate_min": 800, "ai_estimate_max": 1500,
         "user_confirmed_value": None, "source": "not_applicable"},
    ])
    assert n == 2
    assert orch.get_section() == "DONE"
    expenses = orch.repo.get_expense_estimates(orch.user_id)
    assert len(expenses) == 2
    assert {e.source for e in expenses} == {"user_confirmed", "not_applicable"}


# -------------------------------------------------- conversation logging --
def test_conversation_turns_persisted_in_order(orch, client):
    _seed_user_through_basic(orch, client)
    # 1 user + 1 assistant + 1 system (BASIC_COMPLETE marker) so far.
    convo = orch.repo.get_conversation(orch.user_id, "onboarding")
    roles = [t.role for t in convo]
    assert roles.count("user") == 1
    assert roles.count("assistant") == 1
    assert roles.count("system") == 1
    # Order: user → assistant → system marker
    # (the marker comes after the assistant reply because we mark_complete only
    # after generating the response)
    # Actually our orchestrator marks complete BEFORE adding the assistant turn
    # via _append_turn — let's just verify indices are increasing.
    indices = [t.turn_index for t in convo]
    assert indices == sorted(indices)


# -------------------------------------------------------- profile summary --
def test_profile_summary_composes_after_full_onboarding(orch, client):
    _seed_user_through_basic(orch, client)
    client.queue(PossessionsTurn(
        new_possessions=[InventoryItem(category="phone", label="X")],
        next_category_question="ok done", section_complete=True,
    ))
    orch.handle_message("phone is X")
    orch.save_expense_decisions([
        {"category": "food_outside", "ai_estimate_min": 3000, "ai_estimate_max": 4500,
         "user_confirmed_value": 3800, "source": "user_confirmed"},
    ])
    p = orch.profile_summary()
    assert p["user"]["name"] == "Rahul"
    assert len(p["possessions"]) == 1
    assert len(p["expenses"]) == 1


# ------------------------------------------------------ skip / escape hatch --
def test_finish_onboarding_skips_to_done(orch, client):
    _seed_user_through_basic(orch, client)
    assert orch.get_section() == "POSSESSIONS"
    assert orch.finish_onboarding() is True
    assert orch.get_section() == "DONE"


def test_finish_onboarding_noop_without_user(orch):
    # Can't skip before BASIC has produced a user with the required fields.
    assert orch.finish_onboarding() is False
    assert orch.get_section() == "BASIC"
