"""Pass 1 tests for the need/want classifier + Python-computed recommendation."""
from __future__ import annotations

from app.db.models import Item, Probe, TalkPattern, User
from app.flows.orchestrator import JUSTIFICATION_PROBE, Orchestrator
from app.llm.schemas import ClassificationResponse


def _ready_item(orch, name="new phone", category="phone", justification="because i want it"):
    """A probing item whose probes (incl. the justification probe) are all answered."""
    u = orch.repo.create_user(User(name="Rahul", age=20, city="Pune", residence_type="family"))
    item = orch.repo.add_item(Item(user_id=u.id, name=name, category=category,
                                   raw_request=f"i want {name}", status="probing"))
    p = orch.repo.add_probe(Probe(item_id=item.id, question="anything wrong with the current one?"))
    orch.repo.update_probe_answer(p.id, "no it works")
    pj = orch.repo.add_probe(Probe(item_id=item.id, question=JUSTIFICATION_PROBE))
    orch.repo.update_probe_answer(pj.id, justification)
    return u, item


def test_classify_persists_and_flags_mismatch(orch, scripted_client):
    _, item = _ready_item(orch, name="new phone", category="phone",
                          justification="my phone is too old")
    scripted_client.queue(ClassificationResponse(
        class_="want", confidence=0.82, reasoning="current phone works fine",
        flags=["justification_mismatch"], recommendation="wait"))
    row = orch._classify_item(item)
    assert row.classification == "want"
    assert "justification_mismatch" in row.flags
    assert row.recommendation == "wait"
    assert orch.repo.get_latest_classification(item.id).classification == "want"


def test_classify_need_high_conf_is_buy_now(orch, scripted_client):
    _, item = _ready_item(orch, name="sem 5 books", category="books_current_sem")
    # LLM's own recommendation field is deliberately wrong → Python must recompute.
    scripted_client.queue(ClassificationResponse(
        class_="need", confidence=0.9, reasoning="prescribed, none owned",
        flags=[], recommendation="more_info"))
    row = orch._classify_item(item)
    assert row.classification == "need"
    assert row.recommendation == "buy_now"  # need + conf>=0.7 + no flags


def test_classify_need_low_conf_is_more_info(orch, scripted_client):
    _, item = _ready_item(orch, name="tablet", category="tablet")
    scripted_client.queue(ClassificationResponse(
        class_="need", confidence=0.5, reasoning="maybe", flags=[], recommendation="buy_now"))
    assert orch._classify_item(item).recommendation == "more_info"


def test_recommendation_truth_table():
    def mk(cl, conf, fl):
        return ClassificationResponse(class_=cl, confidence=conf, reasoning="x",
                                      flags=fl, recommendation="wait")
    assert Orchestrator._compute_recommendation(mk("need", 0.9, [])) == "buy_now"
    assert Orchestrator._compute_recommendation(mk("need", 0.9, ["f"])) == "more_info"
    assert Orchestrator._compute_recommendation(mk("need", 0.5, [])) == "more_info"
    assert Orchestrator._compute_recommendation(mk("want", 0.95, [])) == "wait"


def test_classify_injects_talk_pattern_fewshot(orch, scripted_client):
    u, item = _ready_item(orch, name="new earbuds", category="earbuds")
    orch.repo.add_talk_pattern(TalkPattern(
        user_id=u.id, marker_phrase="everyone has one", expected_class="want",
        observed_class="need", category="earbuds", note="peer-pressure marker"))
    scripted_client.queue(ClassificationResponse(
        class_="want", confidence=0.7, reasoning="r", flags=[], recommendation="wait"))
    orch._classify_item(item)
    classify_prompt = scripted_client.calls[-1]["contents"]
    assert "everyone has one" in classify_prompt  # learned marker injected as few-shot
