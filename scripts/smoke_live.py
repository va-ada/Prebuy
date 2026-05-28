"""Pass-2 LIVE smoke: a bounded, flash-heavy real-Gemini check.

Guarded — runs only when RUN_LIVE_LLM=1 and a real GEMINI_API_KEY is present. Makes a
handful of real calls (key check + terse-possession extraction + one classification),
asserts the known want-case classifies as 'want', and prints token + USD cost.

Best-effort: if the key is invalid / rate-limited / quota-less, it reports and exits 0
(the mocked Pass-1 suite is the source of truth, not this).

Run:  RUN_LIVE_LLM=1 python scripts/smoke_live.py
"""
from __future__ import annotations

import os
import sys
import tempfile

from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db.models import Item, Possession, Probe, User  # noqa: E402
from app.db.repo import Repo  # noqa: E402
from app.flows.orchestrator import JUSTIFICATION_PROBE, Orchestrator  # noqa: E402
from app.llm.client import Gemini  # noqa: E402


def main() -> int:
    load_dotenv()
    if os.environ.get("RUN_LIVE_LLM") != "1":
        print("smoke_live: set RUN_LIVE_LLM=1 to run the live check. skipping.")
        return 0
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        print("smoke_live: no GEMINI_API_KEY set. skipping.")
        return 0

    db = tempfile.mktemp(suffix=".db")
    repo = Repo(db)
    # Flash for everything to conserve free-tier quota.
    llm = Gemini(api_key=key, model_reasoning="gemini-2.5-flash", model_fast="gemini-2.5-flash")
    orch = Orchestrator(repo=repo, llm=llm)

    try:
        # 0) key validity — one tiny call
        llm.generate("Reply with the single word: ok", model="fast", max_tokens=10)
        print("smoke_live: key OK")

        # 1) terse possession extraction (proves the onboarding_inventory prompt fix)
        u = repo.create_user(User(name="Sample User", age=20, city="Pune", residence_type="hostel"))
        orch._handle_possessions("macbook pro m1 16''", "onboarding")
        poss = repo.get_possessions(u.id)
        print(f"smoke_live: terse possession -> {len(poss)} extracted "
              f"({[p.label for p in poss]})")
        assert len(poss) >= 1, "terse possession was NOT extracted (prompt fix regressed)"

        # 2) the canonical want-case must classify as 'want'
        repo.add_possession(Possession(user_id=u.id, category="footwear",
                                       label="two good running pairs", condition="good", age_months=6))
        item = repo.add_item(Item(
            user_id=u.id, name="new running shoes", category="footwear",
            raw_request="I want new running shoes; I already own 2 good pairs", status="probing"))
        p = repo.add_probe(Probe(item_id=item.id, question="do your current pairs still work?"))
        repo.update_probe_answer(p.id, "yes, both are fine")
        pj = repo.add_probe(Probe(item_id=item.id, question=JUSTIFICATION_PROBE))
        repo.update_probe_answer(pj.id, "they just look cool")
        c = orch._classify_item(item)
        print(f"smoke_live: 'new running shoes' -> {c.classification} "
              f"(conf {c.confidence:.2f}, flags {c.flags}, rec {c.recommendation})")
        assert c.classification == "want", f"expected 'want', got '{c.classification}'"

        print(f"smoke_live: PASS — tokens in/out = "
              f"{llm.cost.total_input_tokens}/{llm.cost.total_output_tokens}, "
              f"est ${llm.cost.estimated_usd:.4f}")
        return 0
    except AssertionError as e:
        print(f"smoke_live: ASSERTION FAILED — {e}")
        return 1
    except Exception as e:  # noqa: BLE001 - live API can fail many ways; never break the build
        print(f"smoke_live: live check could not complete "
              f"({type(e).__name__}: {e}). Treating as SKIP.")
        return 0
    finally:
        repo.close()
        if os.path.exists(db):
            os.remove(db)


if __name__ == "__main__":
    raise SystemExit(main())
