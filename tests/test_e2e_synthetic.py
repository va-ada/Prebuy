"""Pass 1 end-to-end: onboarding → intake → probe → classify → rank → notify →
override → calibration. The LLM is fully scripted; nothing touches the network."""
from __future__ import annotations

from app.flows.orchestrator import Orchestrator
from app.llm.schemas import (
    BasicProfileExtraction,
    CalibrationDiff,
    ClassificationResponse,
    IntentExtraction,
    InventoryItem,
    PossessionsTurn,
    PriorityScoresResponse,
    ProbeQuestions,
)
from tests.conftest import ScriptedClient, make_llm


def test_full_advisor_loop(repo):
    client = ScriptedClient()
    fired: list[str] = []
    orch = Orchestrator(
        repo=repo, llm=make_llm(client),
        notifier=lambda user_id, kind, title, body, priority, tags: fired.append(kind),
    )

    # --- onboarding (BASIC → POSSESSIONS → EXPENSES → DONE) ---
    client.queue(BasicProfileExtraction(
        name="Rahul", age=20, city="Pune", residence_type="family",
        next_question="now your stuff", section_complete=True))
    orch.handle_message("Rahul, 20, Pune, with family")
    client.queue(PossessionsTurn(
        new_possessions=[InventoryItem(category="footwear", label="Nike Pegasus")],
        next_category_question="done", section_complete=True))
    orch.handle_message("nike pegasus shoes, that's it")
    orch.save_expense_decisions([{
        "category": "food_outside", "ai_estimate_min": 3000, "ai_estimate_max": 4500,
        "user_confirmed_value": 3800, "source": "user_confirmed"}])
    assert orch.get_section() == "DONE"

    # --- purchase: intent → probes → answers → classify + score ---
    client.queue(
        IntentExtraction(intent="purchase_request", item="running shoes", raw="x"),
        ProbeQuestions(questions=["a?", "b?", "c?"], category="footwear", reasoning="r"),
    )
    orch.handle_message("I want new running shoes", session_id="purchase")
    item = orch.get_active_item()
    client.queue(
        ClassificationResponse(class_="want", confidence=0.8, reasoning="already owns a pair",
                               flags=["justification_mismatch"], recommendation="wait"),
        PriorityScoresResponse(urgency=30, roi=40, usage_fit=20, longevity=50, reasoning="r"),
    )
    for ans in ("a", "b", "c", "they look cool"):  # last answer = justification → finalize
        orch.handle_message(ans, session_id="purchase")

    assert repo.get_item(item.id).status == "classified"
    assert "classification_complete" in fired
    rows = repo.get_pending_items_sorted(orch.user_id)
    assert len(rows) == 1 and rows[0]["class_"] == "want"

    # --- override want → need triggers calibration learning ---
    c = repo.get_latest_classification(item.id)
    client.queue(
        PriorityScoresResponse(urgency=30, roi=40, usage_fit=20, longevity=50, reasoning="rescored"),
        CalibrationDiff(ai_class="want", marker_phrase="i really need", note="overuses 'need'"),
    )
    orch.record_override(c.id, "need", "i really need them for fitness", item.id)
    patterns = repo.get_talk_patterns(orch.user_id)
    assert len(patterns) == 1 and patterns[0].expected_class == "need"
