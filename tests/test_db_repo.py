"""Pass 1 (synthetic) tests for app.db.repo — round-trip every table, cover unicode,
nulls, JSON columns, FK cascade, and CHECK-constraint enforcement."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.db.models import (
    ClassificationRow,
    ConversationTurn,
    ExpenseEstimate,
    Item,
    Notification,
    Override,
    Possession,
    PriorityScore,
    Probe,
    TalkPattern,
    User,
)
from app.db.repo import Repo

_FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def repo(tmp_path) -> Repo:
    db_path = str(tmp_path / "test.db")
    r = Repo(db_path)
    yield r
    r.close()


@pytest.fixture
def user(repo: Repo) -> User:
    return repo.create_user(User(name="Rahul", age=20, city="Pune", residence_type="family"))


# ------------------------------------------------------------------- users --
def test_user_round_trip(repo: Repo):
    u = repo.create_user(User(name="Test", age=21, height_cm=180))
    assert u.id is not None
    fetched = repo.get_user(u.id)
    assert fetched is not None
    assert fetched.name == "Test"
    assert fetched.age == 21
    assert fetched.height_cm == 180
    assert fetched.created_at is not None and fetched.updated_at is not None


def test_user_update(repo: Repo, user: User):
    user.city = "Pune"
    user.locality = "Kothrud"
    updated = repo.update_user(user)
    assert updated.city == "Pune"
    assert updated.locality == "Kothrud"


def test_user_unicode_hinglish(repo: Repo):
    u = repo.create_user(User(name="राहुल वर्मा", occupation="विद्यार्थी", city="पुणे"))
    fetched = repo.get_user(u.id)  # type: ignore[arg-type]
    assert fetched.name == "राहुल वर्मा"
    assert fetched.occupation == "विद्यार्थी"
    assert fetched.city == "पुणे"


# ----------------------------------------------------------- possessions --
def test_possession_with_json_details(repo: Repo, user: User):
    p = repo.add_possession(Possession(
        user_id=user.id,  # type: ignore[arg-type]
        category="phone",
        label="OnePlus Nord",
        details={"plan_inr": 299, "primary_use": "daily", "nested": {"k": "v"}},
        condition="good",
        age_months=14,
    ))
    fetched = repo.get_possession(p.id)  # type: ignore[arg-type]
    assert fetched.details == {"plan_inr": 299, "primary_use": "daily", "nested": {"k": "v"}}
    assert fetched.condition == "good"


def test_possessions_filter_by_category(repo: Repo, user: User):
    repo.add_possession(Possession(user_id=user.id, category="phone", label="Nord"))  # type: ignore[arg-type]
    repo.add_possession(Possession(user_id=user.id, category="laptop", label="Dell"))  # type: ignore[arg-type]
    repo.add_possession(Possession(user_id=user.id, category="laptop", label="HP"))  # type: ignore[arg-type]
    laps = repo.get_possessions(user.id, category="laptop")  # type: ignore[arg-type]
    assert {p.label for p in laps} == {"Dell", "HP"}
    assert len(repo.get_possessions(user.id)) == 3  # type: ignore[arg-type]


# ---------------------------------------------------- expense_estimates --
def test_expense_estimate_round_trip(repo: Repo, user: User):
    repo.add_expense_estimate(ExpenseEstimate(
        user_id=user.id,  # type: ignore[arg-type]
        category="food_outside",
        ai_estimate_min=3000,
        ai_estimate_max=4500,
        ai_rationale="Pune college student rationale",
        user_confirmed_value=3800,
        source="user_confirmed",
    ))
    items = repo.get_expense_estimates(user.id)  # type: ignore[arg-type]
    assert len(items) == 1
    assert items[0].user_confirmed_value == 3800
    assert items[0].source == "user_confirmed"
    assert items[0].currency == "INR"


def test_expense_estimate_invalid_source_rejected(repo: Repo, user: User):
    # Pydantic Literal type catches this before SQLite ever sees it.
    with pytest.raises(ValidationError):
        ExpenseEstimate(
            user_id=user.id,  # type: ignore[arg-type]
            category="x",
            source="invented_source",  # type: ignore[arg-type]
        )


# ------------------------------------------------------------------ items --
def test_item_status_transitions(repo: Repo, user: User):
    it = repo.add_item(Item(
        user_id=user.id,  # type: ignore[arg-type]
        name="new shoes",
        category="shoes_sports",
        raw_request="want new running shoes",
        status="probing",
    ))
    assert it.dirty is True
    it2 = repo.update_item_status(it.id, "classified")  # type: ignore[arg-type]
    assert it2.status == "classified"
    repo.mark_item_clean(it.id)  # type: ignore[arg-type]
    assert repo.get_item(it.id).dirty is False  # type: ignore[union-attr,arg-type]


def test_item_invalid_status_rejected(repo: Repo, user: User):
    with pytest.raises(ValidationError):
        Item(user_id=user.id, name="x", status="invented")  # type: ignore[arg-type]


# ------------------------------------------------ probes + classifications --
def test_probes_and_classification(repo: Repo, user: User):
    it = repo.add_item(Item(user_id=user.id, name="phone", status="probing"))  # type: ignore[arg-type]
    repo.add_probe(Probe(item_id=it.id, question="do you have one now?", answer="yes, works fine"))  # type: ignore[arg-type]
    repo.add_probe(Probe(item_id=it.id, question="age?", answer="14 months"))  # type: ignore[arg-type]
    probes = repo.get_probes(it.id)  # type: ignore[arg-type]
    assert len(probes) == 2
    assert probes[0].answer == "yes, works fine"

    repo.add_classification(ClassificationRow(
        item_id=it.id,  # type: ignore[arg-type]
        classification="want",
        confidence=0.82,
        reasoning="current phone works, no friction",
        flags=["justification_mismatch", "no_failure"],
        recommendation="wait",
        model="gemini-2.5-pro",
    ))
    fetched = repo.get_latest_classification(it.id)  # type: ignore[arg-type]
    assert fetched.flags == ["justification_mismatch", "no_failure"]
    assert fetched.classification == "want"
    assert fetched.confidence == pytest.approx(0.82)


# ----------------------------------------------------------- priority_scores --
def test_priority_score_round_trip(repo: Repo, user: User):
    it = repo.add_item(Item(user_id=user.id, name="books", status="classified"))  # type: ignore[arg-type]
    repo.add_priority_score(PriorityScore(
        item_id=it.id,  # type: ignore[arg-type]
        urgency=80, roi=70, usage_fit=90, longevity=85,
        need_weight=100, composite=88,
        reasoning="sem 5, no books, prescribed syllabus",
    ))
    latest = repo.get_latest_priority_score(it.id)  # type: ignore[arg-type]
    assert latest.composite == 88
    assert latest.need_weight == 100


def test_priority_score_out_of_range_rejected(repo: Repo, user: User):
    with pytest.raises(ValidationError):
        PriorityScore(
            item_id=1,
            urgency=101, roi=50, usage_fit=50, longevity=50,
            need_weight=50, composite=50,
        )


def test_sql_check_constraints_backstop_via_raw_insert(repo: Repo, user: User):
    """Pydantic catches bad enums first, but the SQL CHECK is also there as a
    backstop for raw-SQL inserts (scripts, the /debug page, future migrations).
    Verify the DB itself enforces the constraints by bypassing the Pydantic layer."""
    it = repo.add_item(Item(user_id=user.id, name="x", status="classified"))  # type: ignore[arg-type]
    with pytest.raises(sqlite3.IntegrityError):
        repo.execute(
            "INSERT INTO items (user_id, name, status) VALUES (?, ?, ?)",
            (user.id, "y", "invented"),
        )
    with pytest.raises(sqlite3.IntegrityError):
        repo.execute(
            """INSERT INTO priority_scores (item_id, urgency, roi, usage_fit,
                                            longevity, need_weight, composite)
               VALUES (?, 101, 50, 50, 50, 50, 50)""",
            (it.id,),
        )


# ------------------------------------------------------------ conversations --
def test_conversations_in_order(repo: Repo, user: User):
    sid = "session-abc"
    for i, (role, content) in enumerate([
        ("user", "hi"),
        ("assistant", "hi rahul"),
        ("user", "main 20 saal ka hu"),
    ]):
        repo.add_conversation_turn(ConversationTurn(
            user_id=user.id,  # type: ignore[arg-type]
            session_id=sid, role=role, content=content, turn_index=i,  # type: ignore[arg-type]
        ))
    turns = repo.get_conversation(user.id, sid)  # type: ignore[arg-type]
    assert [t.content for t in turns] == ["hi", "hi rahul", "main 20 saal ka hu"]


# ----------------------------------------------------------- talk_patterns --
def test_talk_patterns_filter_by_category(repo: Repo, user: User):
    repo.add_talk_pattern(TalkPattern(
        user_id=user.id, marker_phrase="I really need",  # type: ignore[arg-type]
        expected_class="want", observed_class="need", category="phone",
    ))
    repo.add_talk_pattern(TalkPattern(
        user_id=user.id, marker_phrase="genuinely require",  # type: ignore[arg-type]
        category="books",
    ))
    phone = repo.get_talk_patterns(user.id, category="phone")  # type: ignore[arg-type]
    assert len(phone) == 1
    assert phone[0].marker_phrase == "I really need"
    assert len(repo.get_talk_patterns(user.id)) == 2  # type: ignore[arg-type]


# ----------------------------------------------------------------- overrides --
def test_overrides_link_to_classification(repo: Repo, user: User):
    it = repo.add_item(Item(user_id=user.id, name="x", status="classified"))  # type: ignore[arg-type]
    c = repo.add_classification(ClassificationRow(
        item_id=it.id, classification="want", confidence=0.6,  # type: ignore[arg-type]
        recommendation="wait",
    ))
    repo.add_override(Override(classification_id=c.id, new_class="need",  # type: ignore[arg-type]
                               reason="i actually need this for placements"))
    overrides = repo.get_overrides_for_classification(c.id)  # type: ignore[arg-type]
    assert len(overrides) == 1
    assert overrides[0].new_class == "need"


# -------------------------------------------------------------- notifications --
def test_notification_with_payload(repo: Repo, user: User):
    repo.add_notification(Notification(
        user_id=user.id,  # type: ignore[arg-type]
        kind="classification_complete",
        payload={"item": "books", "class": "need", "composite": 88},
        status="sent",
    ))
    fetched = repo.get_notifications(user.id, limit=5)  # type: ignore[arg-type]
    assert len(fetched) == 1
    assert fetched[0].payload == {"item": "books", "class": "need", "composite": 88}
    assert fetched[0].status == "sent"


# ----------------------------------------------------------- FK cascade --
def test_user_delete_cascades(repo: Repo):
    u = repo.create_user(User(name="Cascade Test"))
    repo.add_possession(Possession(user_id=u.id, category="phone"))  # type: ignore[arg-type]
    it = repo.add_item(Item(user_id=u.id, name="x", status="probing"))  # type: ignore[arg-type]
    repo.add_probe(Probe(item_id=it.id, question="?"))  # type: ignore[arg-type]
    repo.add_conversation_turn(ConversationTurn(
        user_id=u.id, session_id="s", role="user", content="hi", turn_index=0,  # type: ignore[arg-type]
    ))
    repo.execute("DELETE FROM users WHERE id = ?", (u.id,))
    assert repo.get_user(u.id) is None  # type: ignore[arg-type]
    assert repo.get_possessions(u.id) == []  # type: ignore[arg-type]
    assert repo.get_conversation(u.id, "s") == []  # type: ignore[arg-type]


# ----------------------------------------------------- convenience queries --
def _load_fixture(name: str):
    return json.loads((_FIXTURES / name).read_text())


def test_get_full_profile_composes_correctly(repo: Repo):
    fx = _load_fixture("synthetic_profile.json")
    u = repo.create_user(User(**fx["user"]))
    for p in fx["possessions"]:
        repo.add_possession(Possession(user_id=u.id, **p))  # type: ignore[arg-type]
    for e in fx["expense_estimates"]:
        repo.add_expense_estimate(ExpenseEstimate(user_id=u.id, **e))  # type: ignore[arg-type]
    profile = repo.get_full_profile(u.id)  # type: ignore[arg-type]
    assert profile["user"]["name"] == "Sample User"
    assert profile["user"]["locality"] == "Kothrud"
    assert len(profile["possessions"]) == 5
    assert any(p["category"] == "phone" for p in profile["possessions"])
    assert len(profile["expenses"]) == 3


def test_pending_items_sorted_by_composite_desc(repo: Repo, user: User):
    items_fx = _load_fixture("synthetic_items.json")
    composites = [40, 88, 25, 30, 70, 20, 78, 15]  # synthetic — exercise sort order
    created_ids = []
    for fx, comp in zip(items_fx, composites, strict=False):
        it = repo.add_item(Item(
            user_id=user.id,  # type: ignore[arg-type]
            name=fx["name"], category=fx["category"],
            raw_request=fx["raw_request"], status="classified",
        ))
        created_ids.append(it.id)
        cls = "need" if fx["expected_class"] == "need" else "want"
        rec = "buy_now" if cls == "need" else "wait"
        repo.add_classification(ClassificationRow(
            item_id=it.id,  # type: ignore[arg-type]
            classification=cls, confidence=0.9, recommendation=rec,
        ))
        repo.add_priority_score(PriorityScore(
            item_id=it.id,  # type: ignore[arg-type]
            urgency=50, roi=50, usage_fit=50, longevity=50,
            need_weight=100 if cls == "need" else 20,
            composite=comp,
        ))
    # Drop one to make sure it's filtered out
    repo.update_item_status(created_ids[7], "dropped")  # premium spotify

    rows = repo.get_pending_items_sorted(user.id)  # type: ignore[arg-type]
    composites_returned = [r["composite"] for r in rows]
    assert composites_returned == sorted(composites_returned, reverse=True)
    assert all(r["status"] in {"probing", "classified", "waiting"} for r in rows)
    # 7 remain (one dropped)
    assert len(rows) == 7


def test_inventory_for_category(repo: Repo, user: User):
    repo.add_possession(Possession(user_id=user.id, category="shoes_sports", label="A"))  # type: ignore[arg-type]
    repo.add_possession(Possession(user_id=user.id, category="shoes_sports", label="B"))  # type: ignore[arg-type]
    repo.add_possession(Possession(user_id=user.id, category="shoes_formal", label="C"))  # type: ignore[arg-type]
    sports = repo.get_inventory_for_category(user.id, "shoes_sports")  # type: ignore[arg-type]
    assert {p.label for p in sports} == {"A", "B"}


def test_persistence_across_connections(tmp_path):
    db_path = str(tmp_path / "persist.db")
    r1 = Repo(db_path)
    u = r1.create_user(User(name="Persisted"))
    r1.add_possession(Possession(user_id=u.id, category="phone", label="X"))  # type: ignore[arg-type]
    r1.close()
    # Re-open as a fresh Repo (proves the file survived).
    r2 = Repo(db_path)
    same = r2.get_user(u.id)  # type: ignore[arg-type]
    assert same is not None and same.name == "Persisted"
    assert len(r2.get_possessions(u.id)) == 1  # type: ignore[arg-type]
    r2.close()
