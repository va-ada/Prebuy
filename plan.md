# Plan: prebuy — Pre-Purchase Need/Want Advisor

> **Status:** This is the original design document. **v1 — the full advisor
> (onboarding, need/want classification, priority ranking, ntfy notifications, password
> gate) — is implemented and tested**; see [README.md](README.md) for current status and
> setup, and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the as-built design. During
> the build, the per-flow modules described below were consolidated into a single
> `app/flows/orchestrator.py` state machine. The v2 (remote access) and v3+ sections
> remain forward-looking roadmap.

---

## Context

You frequently overspend on *wants* because *needs* slip until they become urgent — at
which point you have to spend more than budgeted to catch up. **prebuy** is a
conversational AI advisor you talk to **before** spending. It knows you (built through a
deep onboarding interview), categorises every purchase intent as need vs want,
challenges your justification when the facts don't add up, and maintains a sorted
priority queue so you always know what should be paid for first.

The deployment target is a **Windows spare laptop running 24/7** as a personal server,
reachable from your phone and main laptop over a Tailscale tunnel. Onboarding is done
once, in one sitting. After that, every purchase intent flows through prebuy and the
**dashboard** (single page: profile summary + chat + live priority table) updates
immediately. If you've closed the tab, a **ntfy.sh push notification** lets you know
the work is done.

This plan covers v1 (the MVP, fully local in Docker on your dev laptop) → v2 (migration
to the spare Windows laptop with a one-double-click auto-run) → v3..vN (notifications
polish, outcome learning, budget sync, hardening).

---

## Problem Statement

**Problem:** Impulsive want-spending crowds out budget for needs, forcing
larger-than-planned outlays when needs become urgent. Self-classification of "need vs
want" is unreliable because the buyer is the one being talked into the purchase.

**User:** Rahul Verma — 20, AIML B.Tech sem 5, Demo Institute of Technology. Single user for the
whole lifecycle of this project. Local-only data. Access from his own devices (phone,
main laptop) via a private Tailscale tunnel to the spare laptop.

**Expected output:** A self-hosted web app (Docker on a 24/7 Windows spare laptop,
reachable from anywhere over Tailscale) that:
1. Holds a rich, conversationally-built profile of him built **in a single onboarding
   session** — current possessions, current life situation, AI-estimated monthly
   expenses confirmed by him.
2. Probes any "I want to buy X" intent with category-aware questions.
3. Classifies the purchase as need vs want with chain-of-thought reasoning that
   cross-checks his stated justification against his profile.
4. Maintains a **0–100 composite priority score** per item; the dashboard's live table
   sorts pending items by this score.
5. **Pushes a ntfy.sh notification to his phone** when a classification or ranking
   update completes (so closing the tab doesn't mean missing the result).
6. Learns how *he specifically* phrases needs vs wants and improves trust calibration
   over time.

---

## Assumptions

- Dev laptop: macOS (current machine). Spare laptop: **Windows 10 or 11 with WSL2 +
  Docker Desktop**. Decide WSL2 distro at v2 Phase 1 (Ubuntu 22.04 LTS recommended).
- Python 3.11+ available in Docker images on both machines.
- Rahul has a Google AI Studio account and a working `GEMINI_API_KEY` (free tier is
  sufficient for personal usage in v1 — Gemini 2.5 Flash for cheap calls, 2.5 Pro for
  reasoning-heavy calls).
- Rahul installs the free **ntfy** mobile app (iOS or Android) and subscribes to a
  private topic only he knows. ntfy.sh public server is fine for v1; self-host later.
- Spare laptop stays plugged in, lid open (or set Power Options →
  `On AC Power → Sleep: Never`, `Lid close action: Do nothing`).
- Data is sensitive but personal-only — no cloud DB, no third-party telemetry, no
  cross-user sharing. All persistence is local SQLite mounted as a Docker volume.
- "Access from anywhere" is solved by Tailscale (free Personal plan). Auth is a single
  shared password gate in Streamlit on top of the tunnel.
- LLM hallucination is acceptable risk *for classifications* (Rahul can override and
  the override is logged), but **not** for arithmetic on money — any price/budget math
  is done in Python, never asked of the LLM.
- AI-generated outputs (classifications, ROI scores, recommendations, expense
  estimates) are always labelled as such in the UI per your CLAUDE.md ethics rules,
  and every AI-estimated value is **confirm-or-edit** before it's saved.

---

## Dependencies & Prerequisites

**Accounts / keys**
- Google AI Studio API key with Gemini access → exported as `GEMINI_API_KEY`.
- Tailscale account (free Personal plan) — created at v2 Phase 3.
- ntfy.sh topic name — a long random string Rahul picks (e.g.
  `prebuy-demo-9f3kq7`); set as `NTFY_TOPIC` env var. No signup needed for ntfy.sh.

**Local tooling (dev laptop, macOS)**
- Python 3.11+
- Docker Desktop + Docker Compose v2
- Git
- A code editor (VS Code suggested)

**Spare laptop tooling (Windows, prepared at v2 Phase 1)**
- WSL2 with Ubuntu 22.04
- Docker Desktop for Windows (WSL2 backend enabled)
- Tailscale for Windows
- ntfy mobile app on Rahul's phone

**Python packages (v1)** — versions pinned at Phase 1.4 once we begin execution.
- `streamlit` — chat UI + dashboard
- `google-genai` — Gemini SDK (unified Google AI SDK)
- `pydantic` — model validation and structured outputs
- `python-dotenv` — env var loading
- `httpx` — for ntfy.sh POSTs and any non-SDK HTTP
- `tenacity` — retry decorator for LLM calls
- `pytest`, `pytest-asyncio` — tests
- `ruff` — lint + format
- SQLite is in stdlib; no extra package required.

**No package installs are made by this plan.** Phase 1.4 will pin exact versions in
`requirements.txt` and `requirements-dev.txt`.

---

# v1 — Local MVP with Docker on the dev laptop

**Goal of v1:** A fully working prebuy app on the dev laptop, running in Docker, that
Rahul uses daily for real purchase decisions. Single-page dashboard. Notifications via
ntfy.sh. No remote access yet — that's v2.

## Phase 1 — Project Foundation

**Goal:** Skeleton repo, dependencies, Docker, "hello prebuy" Streamlit page running in
a container.

- [ ] 1.1 — Copy this plan into the repo. Create `/Users/adi/Desktop/prebuy/plan.md`
      with the exact contents of this file.
- [ ] 1.2 — Create directory layout:
  ```
  prebuy/
    app/
      __init__.py
      main.py                  # Streamlit entrypoint — single dashboard
      config.py                # env loading
      logging_setup.py
      db/
        __init__.py
        schema.sql
        repo.py                # DAOs
        models.py              # Pydantic models
      llm/
        __init__.py
        client.py              # Gemini wrapper
        schemas.py             # response Pydantic schemas
        prompts/
          onboarding_basic.md
          onboarding_inventory.md
          onboarding_expenses.md
          probing.md
          classify.md
          priority.md
          calibration.md
      flows/
        __init__.py
        orchestrator.py        # state machine
        onboarding.py
        intake.py
        classify.py
        ranking.py
        calibration.py
      notify/
        __init__.py
        ntfy.py                # push notification client
      ui/
        __init__.py
        dashboard.py           # the one page
        components.py          # profile_card, chat_panel, items_table
    tests/
      test_config.py
      test_db_repo.py
      test_llm_client.py
      test_notify.py
      test_flows_onboarding.py
      test_flows_intake.py
      test_flows_classify.py
      test_flows_ranking.py
      fixtures/
        synthetic_profile.json
        synthetic_items.json
    data/                      # SQLite db lives here (gitignored)
    .env.example
    .gitignore
    .dockerignore
    Dockerfile
    docker-compose.yml
    requirements.txt
    requirements-dev.txt
    Makefile
    README.md
    plan.md                    # this plan
  ```
- [ ] 1.3 — `.env.example` includes `GEMINI_API_KEY=`, `APP_PASSWORD=`,
      `DB_PATH=/data/prebuy.db`, `LLM_MODEL_REASONING=gemini-2.5-pro`,
      `LLM_MODEL_FAST=gemini-2.5-flash`, `NTFY_TOPIC=`,
      `NTFY_SERVER=https://ntfy.sh`. `.gitignore` excludes `.env`, `data/`, `.venv/`,
      `__pycache__/`.
- [ ] 1.4 — Pin versions in `requirements.txt` and `requirements-dev.txt`. Create a
      Python 3.11 venv locally for IDE/linting only; production runs in Docker.
- [ ] 1.5 — Implement `app/config.py` (loads env via `python-dotenv`, fails fast if
      `GEMINI_API_KEY` or `NTFY_TOPIC` missing) and `app/logging_setup.py` (structured
      JSON logs to stdout, no PII, no prompt content).
- [ ] 1.6 — Implement `app/main.py` as a minimal Streamlit page that says "prebuy" and
      shows whether the config loaded.
- [ ] 1.7 — Write `Dockerfile` (multi-stage: builder installs deps, runtime is slim
      python:3.11-slim copying only `app/` + installed wheels). Expose port 8501. Run
      as non-root. Healthcheck = `curl -fs http://localhost:8501/_stcore/health`.
- [ ] 1.8 — Write `docker-compose.yml` with one service `prebuy`, volume mount
      `./data:/data`, env file `.env`, port mapping `8501:8501`, restart policy
      `unless-stopped`, `mem_limit: 1g`.

**Checkpoint:**
- **Pass 1 (synthetic):** `pytest tests/test_config.py` — uses a tmp `.env` with fake
  values, asserts config loads correctly and missing required keys raise `ConfigError`.
- **Pass 2 (real):** `docker compose up --build` → open `http://localhost:8501` →
  placeholder renders → `docker logs` shows config-loaded line with no secrets in logs.

---

## Phase 2 — Data Layer

**Goal:** SQLite schema, Pydantic models, DAO repository — everything in v1 reads/writes
through this layer.

- [ ] 2.1 — Write `app/db/schema.sql` with tables:
  - `users(id PK, name, age, height_cm, occupation, institution, city, residence_type,
    created_at, updated_at)` — single row in v1, schema supports multi-user later.
  - `possessions(id PK, user_id FK, category, label, details_json, condition, age_months,
    updated_at)` — the "major things in your life right now" inventory. category ∈
    {`laptop`, `phone`, `earbuds`, `watch`, `tablet`, `bag`, `transport`, `clothes_*`,
    `shoes_*`, `books_current_sem`, `other`}.
  - `expense_estimates(id PK, user_id FK, category, ai_estimate_min, ai_estimate_max,
    user_confirmed_value, user_notes, currency, period, source, created_at)` —
    AI-proposed monthly figures + Rahul's confirmed value. period defaults to
    `monthly`. source = `ai_proposed` until user edits → `user_confirmed`.
  - `items(id PK, user_id FK, name, category, raw_request, status, created_at,
    updated_at)` — status ∈ {`probing`, `classified`, `purchased`, `dropped`,
    `waiting`}.
  - `probes(id PK, item_id FK, question, answer, asked_at)` — multi-turn probe history.
  - `classifications(id PK, item_id FK, classification, confidence, reasoning,
    flags_json, recommendation, model, created_at)` — classification ∈ {`need`,
    `want`}; recommendation ∈ {`buy_now`, `wait`, `skip`, `more_info`}.
  - `priority_scores(id PK, item_id FK, urgency, roi, usage_fit, longevity, need_weight,
    composite, computed_at)` — all subscores **0..100**, composite **0..100**.
  - `conversations(id PK, user_id FK, session_id, role, content, intent, turn_index,
    created_at)` — full chat log.
  - `talk_patterns(id PK, user_id FK, marker_phrase, expected_class, observed_class,
    note, created_at)` — calibration learnings.
  - `overrides(id PK, classification_id FK, new_class, reason, created_at)` —
    Rahul-disagrees-with-AI log.
  - `notifications(id PK, user_id FK, kind, payload_json, sent_at, status)` — what
    was pushed via ntfy and whether it succeeded.
- [ ] 2.2 — Write `app/db/models.py` — Pydantic v2 models matching each table.
- [ ] 2.3 — Write `app/db/repo.py` — CRUD per table plus: `get_full_profile(user_id)`,
      `get_pending_items_sorted(user_id)`, `get_inventory_for_category(user_id, category)`,
      `get_expense_estimates(user_id)`.
- [ ] 2.4 — Write migration runner in `app/db/__init__.py` — on import, opens SQLite at
      `DB_PATH`, runs `schema.sql` with `CREATE TABLE IF NOT EXISTS`.
- [ ] 2.5 — Fixtures: `tests/fixtures/synthetic_profile.json` with a fake user spanning
      every table, and `synthetic_items.json` with ~10 sample items spanning need/want.

**Checkpoint:**
- **Pass 1 (synthetic):** `pytest tests/test_db_repo.py` — insert fixture rows, read
  back, assert equality. Cover unicode (Hinglish), nulls, round-trips across re-open.
- **Pass 2 (real):** Run in Docker. Write one onboarding turn via a small
  `scripts/seed_real.py`. `docker compose down && up` — confirm row survived
  (proves the volume mount).

---

## Phase 3 — Gemini LLM Service Layer

**Goal:** A clean, testable wrapper around the Gemini SDK with structured outputs,
retries, and cost tracking. Everything LLM-touching in later phases goes through this.

- [ ] 3.1 — Write `app/llm/client.py` with one class `Gemini`:
  - `__init__(api_key, model_reasoning, model_fast)`
  - `generate(prompt, *, model="fast"|"reasoning", response_schema=None,
    temperature=0.2, max_tokens=2048) -> ParsedResponse`
  - Uses `google-genai` SDK; sets `response_mime_type="application/json"` and
    `response_schema=<pydantic-model>` when a schema is passed.
  - Wraps calls with `tenacity` (3 attempts, exponential backoff) on transient errors.
  - Logs token usage and elapsed ms; **never logs prompt content** (privacy).
- [ ] 3.2 — Write `app/llm/schemas.py` with Pydantic models:
  - `OnboardingBasicExtraction { fields: dict, next_question: str, section_complete: bool }`
  - `InventorySnapshot { possessions: list[Possession], gaps_identified: list[str] }`
  - `ExpenseProposal { category: str, min_inr: int, max_inr: int, rationale: str,
    confidence: Literal["low","medium","high"] }` and `ExpenseProposalBatch { items: list[...] }`
  - `ProbeQuestions { questions: list[str], category: str, reasoning: str }`
  - `Classification { class_: Literal["need","want"], confidence: float,
    reasoning: str, flags: list[str], recommendation: Literal[...] }`
  - `PriorityScores { urgency: int, roi: int, usage_fit: int, longevity: int,
    composite: int, reasoning: str }` — **all 0..100**
  - `CalibrationDiff { ai_class: str, marker_phrase: str, note: str }`
- [ ] 3.3 — Prompt templates in `app/llm/prompts/*.md`. Shared SYSTEM block: "You are
      prebuy. You never invent facts. If profile data is missing, ask. Return JSON only.
      All money values in INR. All scores integer 0–100."
- [ ] 3.4 — Add `app/llm/cost.py` — running counter of tokens by call type; surfaced in
      the dashboard footer so Rahul can see "this session: 12k tokens, ~$0.02".
- [ ] 3.5 — Model routing:
  - **Reasoning model (`gemini-2.5-pro`):** classification, priority scoring,
    self-deception checks, calibration diffs, expense proposals.
  - **Fast model (`gemini-2.5-flash`):** intent detection, onboarding extraction,
    probe-question generation, simple transformations.

**Checkpoint:**
- **Pass 1 (synthetic):** `pytest tests/test_llm_client.py` — mock the SDK; verify
  schema attached on `response_schema=` calls, retry triggers on simulated 429,
  Pydantic rejects malformed JSON cleanly.
- **Pass 2 (real):** Live call: classify "I want new running shoes; I already own 2
  good pairs". Assert `class_ == "want"`. Print tokens + USD cost.

---

## Phase 4 — Onboarding Conversation (Single Session, Current-State Focus)

**Goal:** A single uninterrupted onboarding session that captures Rahul's **current
life snapshot**, not his history. Three sections: BASIC → POSSESSIONS → EXPENSES. AI
proposes; Rahul confirms or edits inline.

- [ ] 4.1 — State machine in `app/flows/onboarding.py`:
  ```
  GREET → BASIC → POSSESSIONS → EXPENSES → DONE
  ```
  No pause/resume in v1. Each section must complete before the next starts. If Rahul
  closes the tab mid-session, on next open the dashboard resumes the current section
  from its last-saved field — but it requires completing before normal use.
- [ ] 4.2 — `BASIC` (LLM-driven free-flow with structured extraction):
  - name, age, height, college / occupation + institution + sem, **city + locality**
    (Pune + which suburb — crucial for expense estimation), **residence type**
    (hostel / family / PG / rented flat).
- [ ] 4.3 — `POSSESSIONS` — **"What major things in your life as of today?"** This
      replaces the heavy historical inventory. For each, capture model + age + condition:
  - **Laptop** — model, age, what it's used for (college work, gaming, ML
    coursework), any pain points (slow, battery, storage full).
  - **Phone** — model, age, plan (₹/month), heavy/light use.
  - **Earbuds / headphones** — brand+model, condition, primary use.
  - **Smartwatch / wristwatch** — brand+model if any.
  - **Bag** — backpack/laptop bag, condition.
  - **Transport** — own vehicle / metro pass / walks / Uber-Ola dependence.
  - **Wardrobe (quick scan, no per-piece count)** — rough counts: formal sets, casual
    sets, ethnic (kurta etc.), gym/active, condition flag for "anything close to worn
    out?".
  - **Footwear** — formal, casual sneakers, sports, sandals — rough counts + condition.
  - **Books this sem** — what's prescribed, what he already has, what's missing.
  - **Subscriptions** — Netflix, Spotify, JioSaavn, iCloud, Coursera, etc.
  - **Other major item** — open question, anything significant (gaming console,
    monitor, gym membership, musical instrument…).
  Per-item UI: AI asks one question at a time; Rahul answers; AI extracts; an
  "**AI-extracted — verify**" inline editor lets Rahul correct on the spot.
- [ ] 4.4 — `EXPENSES` — the **AI-proposes-confirm-or-edit** flow (this is the most
      novel UX in v1):
  - Step A: With BASIC + POSSESSIONS context, call Gemini-pro once to produce an
    `ExpenseProposalBatch` covering categories: `food_mess`, `food_outside`,
    `transport`, `prints_assignments`, `books_supplies`, `outings_with_friends`,
    `mobile_recharge`, `subscriptions_total`, `personal_care`,
    `clothing_replacements`, `electronics_misc`, `gifts_festivals_buffer`,
    `savings_target`. Each entry has min/max INR + a one-line rationale (e.g.
    "Pune BTech sem 5, lives in family home → no rent; mess + 4–6 outside meals/wk
    suggests ₹3000–4500 food_outside").
  - Step B: Render the proposals as a compact table on the dashboard. Each row has
    an inline numeric field initially set to the AI midpoint. Rahul does one of
    three things per row:
    1. Accept the midpoint (default).
    2. Type a different number.
    3. Mark `not_applicable`.
  - Step C: A free-text "anything we missed?" field at the bottom for categories the
    AI didn't propose; Rahul types e.g. "₹500/month for gym whey scoop". Gemini-flash
    extracts it into a new row.
  - Step D: On submit, write `expense_estimates` rows with
    `source=ai_proposed` if accepted as-is, `source=user_confirmed` if edited, and
    `source=user_added` for the free-text additions.
  - **Why this approach (and what's saved as memory):** open-ended "what's your
    monthly food budget?" gets vague answers; AI proposing a calibrated range and
    asking for a thumbs-up gets specific answers fast.
- [ ] 4.5 — Persist every field immediately on extraction. If the network drops mid-
      section, the page can re-open and resume from the current section.
- [ ] 4.6 — Dashboard sidebar shows the growing profile as a structured outline,
      updating after each turn. Inline "edit" pencil on every field.
- [ ] 4.7 — At `DONE`, show a one-screen "Here's what I now know about you" summary,
      with a single "Edit anything?" button (opens an inline editor) and a "Looks good
      — let's start" button that transitions to normal dashboard mode.

**Checkpoint:**
- **Pass 1 (synthetic):** `tests/test_flows_onboarding.py` — feed a scripted
  conversation through `orchestrator.handle()` with the LLM mocked. Assert (a)
  GREET→BASIC→POSSESSIONS→EXPENSES→DONE progression, (b) extracted rows match
  fixture, (c) expense proposals → accept/edit/skip paths all produce the right
  `expense_estimates` rows.
- **Pass 2 (real):** Rahul runs onboarding end-to-end. Sidebar matches his answers.
  Specifically test Hinglish ("dheere chalta hai bhai"), corrections mid-section
  ("wait actually 4 not 3"), and the expense flow's three response paths.

---

## Phase 5 — Purchase Intake & Probing

**Goal:** Detect "I want to buy X", route by category, ask 3–5 sharp profile-aware
questions before classifying.

- [ ] 5.1 — Intent detector in `app/flows/intake.py`. Single Gemini-flash call →
      `{intent: purchase_request|other, item: str|null, raw: str}`. On
      `purchase_request`, create an `items` row with `status=probing`.
- [ ] 5.2 — Category mapper — keyword map + fast-model fallback. Maps to one of the
      POSSESSIONS categories.
- [ ] 5.3 — Probe generator — Gemini-pro call with (profile snapshot, possessions in
      that category, expenses snapshot, item, raw request). Returns 3–5 questions
      that reference what Rahul already owns.
  - **phone** + profile says he owns one, age 14 months, condition good → "What's
    wrong with the current one if anything? Has your usage outgrown its specs?
    Specific failure or wanting newer model? If you bought it, would you sell
    current? Ballpark price?"
  - **books** + sem 5 college + books_current_sem missing 2 → "Which subjects?
    Prescribed syllabus or reference? College norm is photocopy/PDF or buy? Approx
    total cost?"
  - **earbuds** + already owns OnePlus Buds, condition good → "Working fine? Lost
    one or both? Use case unchanged? What does the new pair offer that the current
    doesn't?"
- [ ] 5.4 — Probe loop in UI: one question at a time in the chat panel. Rahul can
      answer "skip" or "idk" — stored verbatim; classifier treats as missing signal.
- [ ] 5.5 — On all-answered, transition to `status=classified`-pending → Phase 6.

**Checkpoint:**
- **Pass 1 (synthetic):** `tests/test_flows_intake.py` — feed "I want new running
  shoes" / "thinking of getting AirPods" / "what's the weather". First two create
  items with correct categories; third stays `other`. Mock LLM for probes; assert
  the prompt includes the inventory snapshot.
- **Pass 2 (real):** Rahul types one real purchase intent he's actually considering.
  Probes must reference his actual possessions, not be generic. Reject if generic.

---

## Phase 6 — Need/Want Classifier with Justification Validation

**Goal:** The intellectual core. Classify need vs want with chain-of-thought; cross-check
the stated reason against the profile; flag self-deception.

- [ ] 6.1 — Build `classify.md`. Inputs in prompt:
  - Profile snapshot (basic + relevant possessions + relevant expenses).
  - Item, category, raw request, all probe Q/A.
  - User's stated justification (captured as the final probe: "In one line, why do
    you want this?").
  - Talk-pattern hints (few-shot from Phase 8, when available).
  - Hard rules in the prompt:
    1. Need = no working alternative in possessions + the absence causes real
       friction within Rahul's known context.
    2. Want = a working alternative exists, OR the upgrade reason is novelty /
       aesthetics / status / boredom.
    3. If profile is missing info needed to decide, return
       `recommendation="more_info"` and list missing-info flags.
    4. If stated justification contradicts profile facts, return
       `flags=["justification_mismatch", "<detail>"]` and classify as **want**.
- [ ] 6.2 — `classify_item(item_id) -> Classification` in `app/flows/classify.py`.
      Writes to `classifications`. Computes recommendation from
      `(class_, confidence, flags)`:
      - need + high confidence + no flags → `buy_now`
      - need + low confidence or flags → `more_info`
      - want + any → `wait` (default) or `skip` (queue overloaded)
- [ ] 6.3 — Dashboard rendering: classification card with class badge, confidence,
      expandable reasoning, flags listed, "**I disagree**" override button.
- [ ] 6.4 — Override flow: pick corrected class + one-line reason → write `overrides`
      row. Seeds Phase 8 learning.
- [ ] 6.5 — "**AI-generated — verify**" label on every card per CLAUDE.md.

**Checkpoint:**
- **Pass 1 (synthetic):** `tests/test_flows_classify.py` — 12 hand-crafted cases:
  - Phone works fine + "I need new phone" → `want` + `justification_mismatch`.
  - sem 5 + missing books → `need`, high confidence.
  - 2 worn-out gym shoes + gym-regular + "need new ones" → `need`.
  - 5 good formal shirts + "want new one for placements" → `want`, low-conf,
    upcoming-event context flag.
  - Hinglish stress test.
- **Pass 2 (real):** Walk 3 real items. Read reasoning aloud. Any wrong reasoning
  → fix prompt before Phase 7.

---

## Phase 7 — Priority Ranking Table (0–100 scale, on the dashboard)

**Goal:** All `classified` items appear on the **same dashboard page** in a live,
sorted table by composite priority (0–100). Updates immediately on every new
classification.

- [ ] 7.1 — Define `priority_scores` computation in `app/flows/ranking.py`:
  - Each subscore is **integer 0..100** from a single Gemini-pro call per item:
    - `urgency` (0..100) — time-sensitivity (fees due, semester start, event)
    - `roi` (0..100) — long-term value relative to cost
    - `usage_fit` (0..100) — fills an actual possession gap
    - `longevity` (0..100) — expected useful life
  - `need_weight = 100 if class_=="need" else round(25 * confidence)`
  - `composite = round(0.40*need_weight + 0.25*urgency + 0.20*roi + 0.15*usage_fit)`
    → final composite **0..100**. Weights live in a config block (tunable in v4).
- [ ] 7.2 — Recompute when items are added, when probes update, or when profile
      changes materially (dirty-flag on `items`).
- [ ] 7.3 — Single dashboard layout (`app/ui/dashboard.py`):
  ```
  ┌────────────────────────────────────────────────────────────┐
  │ prebuy                              [token cost] [logout]  │
  ├──────────┬─────────────────────────────────────────────────┤
  │ PROFILE  │  CHAT                                            │
  │ (side)   │  ┌───────────────────────────────────────────┐   │
  │ name     │  │ user: I want to buy new headphones        │   │
  │ college  │  │ ai:   You currently have OnePlus Buds…    │   │
  │ res…     │  │       answer these 4 quick Qs…            │   │
  │ ───────  │  └───────────────────────────────────────────┘   │
  │ POSSES.  │  [text input]                                    │
  │ laptop…  ├─────────────────────────────────────────────────┤
  │ phone…   │  PRIORITY LIST                                   │
  │ books…   │  ┌─────┬──────────┬────┬──────┬───────────────┐  │
  │ ───────  │  │ #   │ item     │class│score │recommendation │  │
  │ EXPENSE  │  ├─────┼──────────┼────┼──────┼───────────────┤  │
  │ food…    │  │ 1   │books sem5│need│ 92   │ buy_now       │  │
  │ trans…   │  │ 2   │shoes(gym)│need│ 78   │ buy_now       │  │
  │          │  │ 3   │watch     │want│ 41   │ wait          │  │
  │ [edit]   │  │ …                                          │  │
  └──────────┴─────────────────────────────────────────────────┘
  ```
  - Streamlit columns: left = profile sidebar (collapsible sections), right = chat
    on top + items table on bottom. Both panels live on the same page.
  - Table is sortable (default composite desc), filterable (need/want, category),
    rows expandable to show full reasoning + override.
- [ ] 7.4 — Row actions: "Mark purchased", "Drop", "Open details".
- [ ] 7.5 — Live refresh: after each classification finishes, `st.rerun()` repaints
      the table.

**Checkpoint:**
- **Pass 1 (synthetic):** `tests/test_flows_ranking.py` — 8 items with crafted
  inputs → assert composite values land in expected ranges and sort order matches.
- **Pass 2 (real):** After Rahul feeds 5+ real items, order must match his gut.
  If "₹3000 watch (want)" outranks "₹400 photocopies for sem 5 (need)", fix
  weights or subscoring prompt before approving the phase.

---

## Phase 8 — Talk-Pattern Learning / Trust Calibration

**Goal:** Learn how *Rahul* specifically phrases need vs want, and use those learnings
to improve future classifications.

- [ ] 8.1 — Calibration step on first launch *after* onboarding completes: 10
      sample items hand-crafted for variety. Rahul classifies each as need/want +
      one-line reason. (Not optional; not pausable.)
- [ ] 8.2 — AI independently classifies the same 10 items using the Phase 6 prompt.
- [ ] 8.3 — Diff: where they disagree, Gemini-pro extracts a `CalibrationDiff`
      describing the marker phrase / reasoning pattern Rahul used vs AI used.
      Stored as `talk_patterns` rows.
- [ ] 8.4 — Few-shot injection: Phase 6 prompts append top-5 most-relevant
      talk-pattern rows for the current category as in-context examples.
- [ ] 8.5 — Continuous learning: every new `overrides` insert triggers a
      `CalibrationDiff` extraction → appended to `talk_patterns`.

**Checkpoint:**
- **Pass 1 (synthetic):** Inject 3 fake overrides; run classification on a similar
  item; assert pattern appears as a few-shot example in the rendered prompt.
- **Pass 2 (real):** After calibration + ~5 real items, inspect `talk_patterns`.
  Patterns must be specific ("uses 'desperately' loosely") not generic.

---

## Phase 9 — Notifications (ntfy.sh) + Auth + Dashboard Polish

**Goal:** Rahul can close the browser tab; when prebuy finishes work, his phone gets a
push. Single password gate. Polished, daily-usable dashboard.

- [ ] 9.1 — `app/notify/ntfy.py`:
  - `notify(title, body, priority="default", tags=None)` → POST to
    `{NTFY_SERVER}/{NTFY_TOPIC}` with `title`, `tags`, `priority` headers. No auth
    needed for `ntfy.sh` public server.
  - Wrapped in `tenacity` retry (best-effort; never block the main flow on a failed
    notify).
  - Every send writes a row to `notifications`.
- [ ] 9.2 — Wire notifications into the flows:
  - Classification complete → notify "Classified '<item>' as <class> (score
    <composite>/100)". Tag: ✅ for need, 💭 for want.
  - High-urgency item (composite ≥ 80, class=need) added to queue → notify "🚨 high-
    priority need: <item>".
  - Override accepted → no notification (Rahul is right there).
  - Calibration session ready → notify "Calibration ready (10 items)" — only if
    Rahul stepped away.
  - Background ranking recompute finished and queue re-sorted → notify "Priority
    list updated (top item: <name>)".
- [ ] 9.3 — Dashboard polish (`app/ui/dashboard.py`, `components.py`):
  - Profile sidebar with collapsible sections (Basic, Possessions, Expenses).
  - Chat panel with user/assistant bubbles.
  - Items table with sortable columns and expandable rows.
  - Footer: token counter + cost estimate.
  - "Edit anywhere" pencil icons.
- [ ] 9.4 — Auth: a single shared password (`APP_PASSWORD`) gate. Streamlit
      `st.session_state` token. Once authenticated, valid for the browser session.
      The Tailscale tunnel (v2) is the real security boundary; the password is
      defence-in-depth.
- [ ] 9.5 — Error states: graceful messages on Gemini timeout, rate limit, schema
      validation failure, DB write failure, ntfy delivery failure. Never blank-screen.
- [ ] 9.6 — `/debug` page (env-flag-gated): last 10 LLM calls (model, ms, tokens),
      last 10 notifications, current session id, profile snapshot JSON.
- [ ] 9.7 — End-to-end scripted test (`tests/test_e2e_synthetic.py`): full flow
      from onboarding through intake → classification → table refresh → notification
      fire (mocked) → override → talk_patterns updated.

**Checkpoint:**
- **Pass 1 (synthetic):** e2e test green; `tests/test_notify.py` verifies POST
  body, retry, DB row.
- **Pass 2 (real):** Rahul uses prebuy for **7 consecutive days** for every
  purchase decision ≥ ₹200. Close the tab after some intakes; verify notifications
  arrive on phone via ntfy app. Log recommendation match rate; < 70% → revisit
  Phase 6 / Phase 8 prompts before declaring v1 done.

---

## Phase 10 — Dockerize on Dev Laptop (Solid)

**Goal:** Phases 1–9 run cleanly in Docker, ready to copy to the Windows spare laptop.

- [ ] 10.1 — Confirm `Dockerfile` is multi-stage, non-root, slim base, no dev deps
      in the runtime image.
- [ ] 10.2 — `.dockerignore` excludes `tests/`, `.venv/`, `data/`, `.env`, `.git/`,
      `__pycache__/`.
- [ ] 10.3 — Compose volume `./data:/data`; named volume for logs optional.
- [ ] 10.4 — `Makefile` targets: `make up`, `make down`, `make logs`, `make rebuild`,
      `make backup` (tars data dir), `make test` (pytest in a transient container).
- [ ] 10.5 — Resource limits in compose (`mem_limit: 1g`).
- [ ] 10.6 — `scripts/backup_sqlite.sh` — uses sqlite `.backup` for safe snapshots.

**Checkpoint:**
- **Pass 1 (synthetic):** `make rebuild && make up` from scratch (delete data
  first) → app boots → onboarding loads.
- **Pass 2 (real):** `make backup` produces a usable archive; restore into clean
  data dir, `make up`, profile + items intact.

---

## v1 Final Verification

- [ ] All Phase 1–10 Pass 1 tests green (`make test` passes in container).
- [ ] All Phase 1–10 Pass 2 tests done with Rahul's real data.
- [ ] 7-day real-use trial complete (Phase 9 Pass 2) with ≥ 70% recommendation match.
- [ ] At least 5 ntfy.sh notifications received on Rahul's phone during the trial,
      none missed (verified against `notifications` table).
- [ ] No PII or secrets in container logs.
- [ ] Token spend tracked; full week ≤ ~$3 USD on Gemini given mostly Flash usage.
- [ ] `make backup` + restore tested end-to-end.

If any of these fail, do not start v2.

---

# v2 — Migration to Windows Spare Laptop, Auto-Run, Reachable From Anywhere

**Goal of v2:** The Windows spare laptop runs prebuy 24/7. A **single double-click of
`run-prebuy.bat`** is all that's needed to bring everything up after a reboot or update.
Rahul reaches it from phone and main laptop via Tailscale.

## Phase 1 — Windows Spare Laptop Preparation

- [ ] 1.1 — Inventory the Windows laptop: Windows 10 or 11, RAM, free disk space,
      charger always-on.
- [ ] 1.2 — Power Options: `On AC Power → Sleep: Never`, `Hard disk turn off:
      Never`, `Lid close action: Do nothing` (if laptop). Disable Windows Update
      auto-reboot during active hours (set active hours wide).
- [ ] 1.3 — Enable WSL2: PowerShell `wsl --install` → installs Ubuntu 22.04 by
      default. Reboot. `wsl --set-default-version 2`.
- [ ] 1.4 — Install Docker Desktop for Windows. In settings: enable "Use WSL 2
      based engine" + "Start Docker Desktop when you log in" + "Run Docker Desktop
      at system startup".
- [ ] 1.5 — Auto-login configuration (so reboot brings everything back without
      manual login): `netplwiz` → uncheck "Users must enter a username and
      password" for the prebuy user account. (Acceptable since the machine is in
      Rahul's home; Tailscale + APP_PASSWORD remain the real security layers.)
- [ ] 1.6 — Network: home router DHCP reservation pinning the laptop's LAN IP.
- [ ] 1.7 — Folder layout: project at `C:\prebuy\` containing:
      `app/`, `data/`, `logs/`, `.env`, `docker-compose.yml`, `run-prebuy.bat`,
      `install-service.bat`, `update.bat`, `backup.bat`, `README-windows.md`.

## Phase 2 — Auto-Run Setup (`run-prebuy.bat` — the double-click command file)

- [ ] 2.1 — Write `run-prebuy.bat`. Pseudo-flow:
  ```
  @echo off
  cd /d C:\prebuy
  if not exist .env (
      echo .env missing — run setup first
      pause
      exit /b 1
  )
  docker compose pull
  docker compose up -d --build
  echo prebuy is running. Tailscale URL: http://<hostname>.<tailnet>.ts.net:8501
  timeout /t 5
  start "" "http://localhost:8501"
  ```
- [ ] 2.2 — Write `setup.bat` (first-time setup only):
  - Copies `.env.template` → `.env`, prompts for `GEMINI_API_KEY`, `APP_PASSWORD`,
    `NTFY_TOPIC` (uses PowerShell `Read-Host -AsSecureString` for secrets).
  - Pulls images, runs migrations, opens Tailscale admin URL for join.
- [ ] 2.3 — Write `install-service.bat` — choose **one** of:
  - **Option A (recommended):** Windows Task Scheduler — `schtasks /create
    /tn "prebuy" /tr "C:\prebuy\run-prebuy.bat" /sc onstart /rl highest
    /ru SYSTEM /f`. Runs on boot, before any user login.
  - **Option B:** [NSSM](https://nssm.cc/) wraps `docker compose up`
    as a true Windows service.
  Both achieve "starts on reboot without manual interaction"; Task Scheduler is
  zero extra software. Decide at execution time.
- [ ] 2.4 — Write `update.bat` — `cd C:\prebuy && git pull && docker compose pull
      && docker compose up -d --build`. Idempotent.
- [ ] 2.5 — Write `backup.bat` — copies SQLite via `docker exec` + `sqlite3 .backup`
      to `C:\prebuy\backups\prebuy-YYYY-MM-DD.db`. Schedule via Task Scheduler
      nightly. Retain last 14.
- [ ] 2.6 — Health-check script `health.bat` — curls
      `http://localhost:8501/_stcore/health`; if non-200 for 60 seconds, restart
      the compose stack and send an ntfy.sh notification "prebuy auto-restarted at
      <timestamp>".

## Phase 3 — Remote Access (Tailscale)

- [ ] 3.1 — Install Tailscale for Windows on the spare laptop, sign in, get the
      MagicDNS hostname (e.g. `prebuy.tail<id>.ts.net`).
- [ ] 3.2 — Install Tailscale on Rahul's phone (iOS/Android) + main MacBook; join
      the same tailnet.
- [ ] 3.3 — Test access: `http://prebuy.tail<id>.ts.net:8501` reachable from each
      device. (Tailscale Funnel is optional if Rahul ever wants a public URL —
      not enabled by default.)
- [ ] 3.4 — Bind Streamlit to `0.0.0.0` inside the container, but configure
      Windows Firewall to allow inbound 8501 **only** on the Tailscale interface
      (`Set-NetFirewallProfile` + a rule with `InterfaceAlias=Tailscale`). Keep
      8501 blocked on the LAN/Wi-Fi profile.
- [ ] 3.5 — Confirm `APP_PASSWORD` gate is active and a wrong password truly
      blocks access (defence-in-depth behind the tunnel).

## Phase 4 — End-to-End Smoke Test From Outside

- [ ] 4.1 — Phone on **mobile data** (turn Wi-Fi off) → open tailnet URL → log
      in → run one full classification → confirm ntfy notification arrives.
- [ ] 4.2 — Hard reboot the Windows laptop. Within 2 minutes (Tailscale + Docker
      Desktop autostart + Task Scheduler kick-in), prebuy is reachable again.
- [ ] 4.3 — Unplug the dev laptop and the home Mac entirely; verify the spare
      laptop is fully independent (no shared state).
- [ ] 4.4 — Simulate Docker Desktop crash (Task Manager → kill `Docker
      Desktop.exe`); verify it restarts (Docker Desktop has its own auto-restart;
      our Task Scheduler is the second line of defence).

**v2 Final Verification:**
- 3 consecutive clean reboots → app comes back automatically within 2 min each.
- Remote access from phone on mobile data works.
- 14 nightly backups present.
- `run-prebuy.bat` on the desktop brings the stack up after a manual `docker
  compose down`.
- ntfy notifications arrive on Rahul's phone in real time.

---

# v3 — Notifications & Daily-Use Polish

- [ ] Configurable notification rules (only `need` items? quiet hours? thresholds).
- [ ] Daily digest at a chosen time ("3 pending items, top priority: X").
- [ ] Push when a high-urgency need has sat unactioned for >48h.
- [ ] Calendar pull (Google Calendar) for upcoming events that imply spend
      (placements, festivals, fees).
- [ ] Manual money-in / money-out log; current discretionary balance in sidebar.

---

# v4 — Outcome Learning Loop

- [ ] Post-purchase follow-up: N days after `Mark purchased`, ask "Was it worth
      it? 1–5 + one line". Store in `outcomes`.
- [ ] Tune the four weights (need_weight / urgency / roi / usage_fit) using
      `outcomes` data (small grid search, no live training).
- [ ] Stats page: "Things you bought and rated ≥4 after purchase: X%. ≤2: Y%.
      Want→regret rate: Z%."

---

# v5 — Budget Sync (Optional, Privacy-Heavy)

- [ ] Manual CSV import from bank/UPI statements; never API integrations that
      store credentials.
- [ ] Spending categorisation against the Phase 4.4 expense categories.
- [ ] Variance alerts: "you're 30% over food_outside this month".

---

# vN — Hardening & Documentation

- [ ] `README.md`: setup on a fresh Windows laptop, how `run-prebuy.bat` and the
      Task Scheduler/NSSM service work, where data lives, backup/restore, key
      rotation, what to do if Gemini is down.
- [ ] Basic monitoring: 10-min `docker stats` snapshots; simple `/status` HTML
      page; weekly token-spend ntfy notification.
- [ ] Log rotation via Docker log-opts (`max-size=10m`, `max-file=5`).
- [ ] Encrypted off-box backup (rclone → encrypted folder on Google Drive),
      scheduled weekly. Only after Rahul is comfortable with cloud-touching
      backups.
- [ ] Failure-mode runbook.
- [ ] Decide whether to open up to one friend → multi-user migration (schema
      already supports it; need per-user `APP_PASSWORD` and per-user data
      isolation in the UI).

---

## Risks & Open Questions

**Risks**
- **LLM trust drift.** Overriding too often biases the calibration data.
  Mitigation: cap talk-pattern influence at top-K examples; show prompt content
  on `/debug`; manual review of `overrides` table at v1-final.
- **Gemini structured-output failures.** Strict JSON sometimes returns partial.
  Mitigation: Pydantic validation + 2 retries with a prompt-repair turn; surface
  an "AI returned bad data, asking again" UI message.
- **Cost creep.** Reasoning calls (Pro) are pricier. Mitigation: route ≥80% of
  calls to Flash; running cost in dashboard footer; weekly cap configurable.
- **Single point of failure on the spare laptop.** If it dies or is stolen, all
  data is gone. Mitigation: nightly backups; vN adds encrypted off-box backup.
- **ntfy.sh public server.** Anyone who learns the topic name can subscribe.
  Mitigation: random 12+ char topic in `NTFY_TOPIC`; never log topic in
  diagnostics; self-host ntfy on the spare laptop later if needed.
- **LLM data exposure.** Gemini sees profile + items text. Rahul should
  consciously decide what categories to share (e.g. health). Mitigation: per-
  category "redact when sending to LLM" flag (v3 work item).
- **Self-deception loop.** If Rahul trusts the AI too much and stops thinking,
  the system *reduces* his agency. Mitigation: AI always shows reasoning, flags,
  and override path; never hides its work.
- **Windows reliability quirks.** Windows Update can force reboots; Docker
  Desktop sometimes hangs. Mitigation: Task Scheduler restart job (Phase 2.6
  health.bat) + ntfy alert on auto-restart.
- **CLAUDE.md alignment.** This plan follows: Step 0 (problem + user + output
  defined), Two-Pass Rule at every checkpoint, AI-generated labels everywhere,
  no fabricated data, ask before adding deps. If any execution step would
  violate these, stop and flag.

**Open Questions** (decide during execution, not blocking the plan)
- O1 — `run-prebuy.bat` vs `.ps1`: `.bat` is double-clickable out of the box.
  Recommendation: `.bat` as the entrypoint, calling PowerShell internally for
  secure prompts.
- O2 — Task Scheduler vs NSSM at v2 Phase 2.3. Recommendation: Task Scheduler
  (zero extra installs).
- O3 — Self-host ntfy at v3 vs stay on `ntfy.sh`. Stay on public for v1/v2;
  self-host once a real reason emerges.
- O4 — Priority weights (0.40 / 0.25 / 0.20 / 0.15). Hard-coded in v1; tunable
  via outcomes in v4.
- O5 — Tailscale Funnel (public URL) — not enabled. Revisit only if Rahul
  decides to share with a friend (vN).
