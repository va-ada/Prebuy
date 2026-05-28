"""Pass 1 tests for priority scoring — the Python composite math + sort order."""
from __future__ import annotations

from app.db.models import ClassificationRow, Item, User
from app.flows.orchestrator import Orchestrator
from app.llm.schemas import PriorityScoresResponse


def test_compute_priority_need_vs_want_exact_math():
    sc = PriorityScoresResponse(urgency=80, roi=70, usage_fit=90, longevity=85, reasoning="r")
    # need → need_weight 100; 0.4*100 + 0.25*80 + 0.2*70 + 0.15*90 = 87.5 → 88
    nw, comp = Orchestrator._compute_priority("need", 0.9, sc)
    assert (nw, comp) == (100, 88)
    # want, conf 0.8 → need_weight round(20.0)=20; 0.4*20 + 20 + 14 + 13.5 = 55.5 → 56
    nw2, comp2 = Orchestrator._compute_priority("want", 0.8, sc)
    assert (nw2, comp2) == (20, 56)


def test_compute_priority_clamped_to_100():
    sc = PriorityScoresResponse(urgency=100, roi=100, usage_fit=100, longevity=100, reasoning="r")
    nw, comp = Orchestrator._compute_priority("need", 1.0, sc)
    assert comp == 100 and 0 <= nw <= 100


def test_score_item_persists_python_composite(orch, scripted_client):
    u = orch.repo.create_user(User(name="Rahul", age=20, city="Pune", residence_type="family"))
    item = orch.repo.add_item(Item(user_id=u.id, name="x", category="phone", status="probing"))
    classification = orch.repo.add_classification(ClassificationRow(
        item_id=item.id, classification="want", confidence=0.8, recommendation="wait"))
    scripted_client.queue(PriorityScoresResponse(urgency=80, roi=70, usage_fit=90,
                                                 longevity=85, reasoning="r"))
    score = orch._score_item(item, classification)
    assert score.need_weight == 20 and score.composite == 56  # from Python, not the LLM


def test_need_outranks_want_in_table(orch, scripted_client):
    u = orch.repo.create_user(User(name="Rahul", age=20, city="Pune", residence_type="family"))

    def _scored(name, cls, conf, scores):
        it = orch.repo.add_item(Item(user_id=u.id, name=name, category="x", status="probing"))
        c = orch.repo.add_classification(ClassificationRow(
            item_id=it.id, classification=cls, confidence=conf,
            recommendation="buy_now" if cls == "need" else "wait"))
        scripted_client.queue(PriorityScoresResponse(
            urgency=scores[0], roi=scores[1], usage_fit=scores[2], longevity=scores[3], reasoning="r"))
        orch._score_item(it, c)
        orch.repo.update_item_status(it.id, "classified")

    _scored("sem 5 photocopies", "need", 0.9, (70, 60, 80, 50))  # cheap need
    _scored("smartwatch", "want", 0.5, (30, 40, 20, 60))         # pricey want

    rows = orch.repo.get_pending_items_sorted(u.id)
    assert rows[0]["name"] == "sem 5 photocopies"
    assert rows[0]["composite"] > rows[1]["composite"]
