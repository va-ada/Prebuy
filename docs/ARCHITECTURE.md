# Architecture

prebuy is a single-page [Streamlit](https://streamlit.io/) app over a small,
well-separated Python core. One process, one SQLite file, one user.

## Module map

```
app/
  config.py          env loading + validation (fail-fast on missing secrets)
  logging_setup.py   structured JSON logs to stdout; redacts secrets; never logs prompts
  main.py            Streamlit entrypoint → dashboard.render()
  db/
    schema.sql       11 tables (users, possessions, expense_estimates, items, probes,
                     classifications, priority_scores, conversations, talk_patterns,
                     overrides, notifications)
    models.py        Pydantic v2 models, one per table
    repo.py          all CRUD + convenience queries (get_full_profile,
                     get_pending_items_sorted, …); owns the connection (WAL, autocommit)
  llm/
    client.py        Gemini wrapper: structured outputs, tenacity retries (incl. 429),
                     reasoning→fast fallback, token/cost logging
    schemas.py       Pydantic response schemas passed as response_schema
    cost.py          token + estimated-USD tracker, per-session call cap
    prompts/*.md     one prompt per task (str.format templates)
  flows/
    orchestrator.py  THE state machine — onboarding + purchase flow (see below)
  notify/
    ntfy.py          best-effort ntfy.sh push; never raises into a flow
  ui/
    auth.py          constant-time password gate
    dashboard.py     the one page; wires repo + llm + orchestrator
    components.py    profile sidebar, chat, expense editor, classification card, priority table
```

## State is DB-derived (not session state)

The orchestrator never keeps flow state in Streamlit's `session_state`. "What to do
next" is always recomputed from the database, which makes the app crash- and
refresh-safe (close the tab mid-flow and reopen — it resumes exactly where it was):

- **Onboarding section** = derived from which profile fields exist + sentinel
  `"<SECTION>_COMPLETE"` rows in `conversations`. `get_section()` returns
  `BASIC → POSSESSIONS → EXPENSES → DONE`.
- **Active purchase** = the single `items` row with `status='probing'`.
- **Next probe question** = the first `probes` row for that item with `answer IS NULL`.
- **Finalization** = an item with all probes answered but still `probing` is
  auto-completed on next render (`resume_if_complete`).

## Request lifecycle (a purchase)

```
user message
  → dashboard.handle_message(session_id="purchase")
    → orchestrator._handle_purchase
       ├─ active probing item?  → store answer, ask next probe   (DB)
       └─ else → detect intent (LLM, fast)
                 → create item, generate probes (LLM, reasoning)  (DB)
   …answers collected one per turn…
    → _finalize_item
       → classify (LLM, reasoning) → persist classification + Python recommendation
       → score   (LLM, reasoning) → Python composite → persist priority_scores
       → notify (ntfy, best-effort) → notifications row
  → st.rerun() repaints the live priority table
```

Override → `record_override` logs it, re-scores with the corrected class, and runs
calibration (LLM) to learn a `talk_patterns` marker injected into future classifies.

## The money/score boundary

The LLM proposes sub-scores and a class; **Python owns all arithmetic and the final
recommendation** (`orchestrator._compute_priority`, `_compute_recommendation`). This
keeps numeric outputs deterministic and auditable regardless of model drift.

## Demo persona

All sample/test data uses a fictional persona — **"Sample User" / "Rahul Verma",
20, Pune (Kothrud), Demo Institute of Technology** — never real personal data.
`scripts/seed_demo.py` (`make demo`) seeds it; `tests/fixtures/` uses it.

## Testing (two-pass)

- **Pass 1 (synthetic):** `pytest` — the LLM is fully mocked via `tests/conftest.py`'s
  `ScriptedClient`; no network, no key. This is what CI runs.
- **Pass 2 (real):** `RUN_LIVE_LLM=1 python scripts/smoke_live.py` — a bounded,
  flash-heavy live check that classifies a known want-case and prints token cost.
