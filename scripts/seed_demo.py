"""Seed a fictional demo profile + a few classified items so the dashboard is
non-empty on first open.

Pure DB writes — no LLM, no network, NO real personal data. Idempotent: re-running
detects the demo user and exits 0.

Run:  DB_PATH=data/prebuy.db python scripts/seed_demo.py    (or `make demo`)
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db.models import (  # noqa: E402
    ClassificationRow,
    ConversationTurn,
    ExpenseEstimate,
    Item,
    Possession,
    PriorityScore,
    User,
)
from app.db.repo import Repo  # noqa: E402

DEMO_NAME = "Sample User"

POSSESSIONS = [
    {"category": "phone", "label": "OnePlus Nord CE 3", "condition": "good",
     "age_months": 14, "details": {"plan_inr": 299}},
    {"category": "laptop", "label": "Dell Inspiron 15", "condition": "okay",
     "age_months": 30, "details": {"use": "college + ml"}},
    {"category": "earbuds", "label": "OnePlus Buds Z2", "condition": "good", "age_months": 6},
    {"category": "footwear", "label": "Nike Revolution (gym)", "condition": "worn", "age_months": 22},
    {"category": "books_current_sem", "label": "AI — Russell & Norvig", "condition": "new", "age_months": 1},
]

EXPENSES = [
    {"category": "food_outside", "ai_estimate_min": 3000, "ai_estimate_max": 4500,
     "ai_rationale": "Pune BTech, lives with family", "user_confirmed_value": 3800,
     "source": "user_confirmed"},
    {"category": "transport", "ai_estimate_min": 800, "ai_estimate_max": 1500,
     "ai_rationale": "short bus/auto", "user_confirmed_value": 1200, "source": "user_confirmed"},
    {"category": "subscriptions_total", "ai_estimate_min": 200, "ai_estimate_max": 600,
     "ai_rationale": "music streaming", "source": "ai_proposed"},
]

# Pre-classified items so the priority table is populated. composite values match the
# app's 0.40/0.25/0.20/0.15 weighting (need_weight=100 for need; round(25*conf) for want).
ITEMS = [
    {"name": "sem 5 textbooks", "category": "books_current_sem", "raw": "need prescribed books",
     "cls": "need", "conf": 0.9, "rec": "buy_now",
     "scores": (90, 85, 90, 80), "need_weight": 100, "composite": 93},
    {"name": "OnePlus Watch 2", "category": "watch", "raw": "thinking of a smartwatch",
     "cls": "want", "conf": 0.7, "rec": "wait",
     "scores": (30, 40, 25, 60), "need_weight": 18, "composite": 26},
]


def main() -> int:
    db_path = os.environ.get("DB_PATH", "data/prebuy.db")
    repo = Repo(db_path)
    if any(u.name == DEMO_NAME for u in repo.list_users()):
        print(f"[seed_demo] already seeded ({DEMO_NAME}); nothing to do.")
        repo.close()
        return 0

    u = repo.create_user(User(
        name=DEMO_NAME, age=20, height_cm=175, occupation="BTech AIML sem 5",
        institution="Demo Institute of Technology", city="Pune", locality="Kothrud",
        residence_type="family",
    ))
    for p in POSSESSIONS:
        repo.add_possession(Possession(user_id=u.id, **p))
    for e in EXPENSES:
        repo.add_expense_estimate(ExpenseEstimate(user_id=u.id, **e))
    for it in ITEMS:
        item = repo.add_item(Item(user_id=u.id, name=it["name"], category=it["category"],
                                  raw_request=it["raw"], status="classified"))
        repo.add_classification(ClassificationRow(
            item_id=item.id, classification=it["cls"], confidence=it["conf"],
            reasoning="(demo seed — not a real AI verdict)", flags=[],
            recommendation=it["rec"], model="demo-seed"))
        urg, roi, fit, lon = it["scores"]
        repo.add_priority_score(PriorityScore(
            item_id=item.id, urgency=urg, roi=roi, usage_fit=fit, longevity=lon,
            need_weight=it["need_weight"], composite=it["composite"],
            reasoning="(demo seed)"))

    # Mark onboarding complete (sentinel turns) so the app opens straight into the advisor.
    for idx, section in enumerate(("POSSESSIONS", "EXPENSES")):
        repo.add_conversation_turn(ConversationTurn(
            user_id=u.id, session_id="onboarding", role="system",
            content=f"{section}_COMPLETE", turn_index=idx))

    print(f"[seed_demo] seeded '{DEMO_NAME}': {len(POSSESSIONS)} possessions, "
          f"{len(EXPENSES)} expenses, {len(ITEMS)} classified items.")
    repo.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
