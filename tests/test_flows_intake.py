"""Pass 1 tests for purchase intake + the probe loop (LLM mocked)."""
from __future__ import annotations

from app.db.models import ConversationTurn, Possession, User
from app.llm.schemas import IntentExtraction, ProbeQuestions


def _seed_done(orch):
    """Create a user with a footwear possession and mark onboarding complete so
    get_section() == 'DONE'."""
    u = orch.repo.create_user(User(name="Rahul", age=20, city="Pune", residence_type="family"))
    orch.repo.add_possession(Possession(user_id=u.id, category="footwear",
                                         label="Nike Pegasus", condition="good", age_months=8))
    for idx, section in enumerate(("POSSESSIONS", "EXPENSES")):
        orch.repo.add_conversation_turn(ConversationTurn(
            user_id=u.id, session_id="onboarding", role="system",
            content=f"{section}_COMPLETE", turn_index=idx))
    assert orch.get_section() == "DONE"
    return u


def test_other_intent_creates_no_item(orch, scripted_client):
    _seed_done(orch)
    scripted_client.queue(IntentExtraction(intent="other", item=None, raw="what's the weather"))
    orch.handle_message("what's the weather", session_id="purchase")
    assert orch.get_active_item() is None
    assert orch.repo.get_pending_items_sorted(orch.user_id) == []


def test_purchase_request_creates_item_and_probes(orch, scripted_client):
    _seed_done(orch)
    scripted_client.queue(
        IntentExtraction(intent="purchase_request", item="running shoes",
                         raw="I want new running shoes"),
        ProbeQuestions(questions=["Do your current shoes still work?", "What's wrong with them?",
                                  "How often do you run?"], category="footwear", reasoning="owns a pair"),
    )
    result = orch.handle_message("I want new running shoes", session_id="purchase")
    item = orch.get_active_item()
    assert item is not None and item.status == "probing"
    assert item.category == "footwear"  # keyword mapping
    probes = orch.repo.get_probes(item.id)
    assert len(probes) == 4  # 3 generated + the fixed justification probe
    assert probes[-1].question == "In one line, why do you want this?"
    assert "1/4" in result.assistant_message  # asks the first of four


def test_probe_prompt_includes_inventory_snapshot(orch, scripted_client):
    _seed_done(orch)
    scripted_client.queue(
        IntentExtraction(intent="purchase_request", item="running shoes", raw="x"),
        ProbeQuestions(questions=["a?", "b?", "c?"], category="footwear", reasoning="r"),
    )
    orch.handle_message("I want new running shoes", session_id="purchase")
    probing_call = scripted_client.calls[1]  # 0 = intent, 1 = probe generation
    assert "Nike Pegasus" in probing_call["contents"]  # references real inventory


def test_probe_loop_one_at_a_time_skip_stored_verbatim(orch, scripted_client):
    _seed_done(orch)
    scripted_client.queue(
        IntentExtraction(intent="purchase_request", item="shoes", raw="x"),
        ProbeQuestions(questions=["q1?", "q2?", "q3?"], category="footwear", reasoning="r"),
    )
    orch.handle_message("I want shoes", session_id="purchase")
    item = orch.get_active_item()
    orch.handle_message("skip", session_id="purchase")  # answer q1 with 'skip'
    probes = orch.repo.get_probes(item.id)
    assert probes[0].answer == "skip"   # stored verbatim
    assert probes[1].answer is None     # only one answered; loop advances one at a time
    assert orch.get_active_item() is not None  # not finalized yet
