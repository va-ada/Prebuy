# prebuy

[![CI](https://github.com/va-ada/Prebuy/actions/workflows/ci.yml/badge.svg)](https://github.com/va-ada/Prebuy/actions/workflows/ci.yml)

**A pre-purchase need/want advisor.** prebuy is a conversational AI you talk to
*before* you spend. It learns your current life context once, then for every
"I want to buy X" it asks a few sharp questions, classifies the purchase as a
**need** or a **want** — cross-checking your stated reason against what you
actually own — and keeps a live, 0–100 **priority queue** of everything pending.

It exists because self-classifying "do I need this?" is unreliable: the person
deciding is the same person being talked into the purchase. prebuy is the neutral
second opinion that shows its reasoning and lets you override it.

Single-user, private, self-hosted. Your data stays in a local SQLite file — no
cloud database, no third-party telemetry.

> **Note:** classifications, scores, and estimates are AI-generated and labelled as
> such in the UI. They’re decision *support* — always reviewable and overridable.

---

## Screenshots

`docs/img/dashboard.png` — the single-page dashboard (profile sidebar · purchase chat ·
live priority table). _(Add a screenshot after first run; see `make demo` below.)_

---

## Quickstart (Docker)

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) and a
free **Google AI Studio** API key.

```bash
# 1. Get a Gemini API key (free tier is enough): https://aistudio.google.com/apikey

# 2. Configure secrets
cp .env.example .env
#   then edit .env and set:
#     GEMINI_API_KEY=...          your key
#     APP_PASSWORD=...            any string you'll type to unlock the app
#     NTFY_TOPIC=prebuy-<random>  a long random string (for phone push; optional)

# 3. Build + run
make up                # == docker compose up -d --build
# (optional) populate a fictional demo profile so the dashboard isn't empty:
make demo

# 4. Open the app and enter your APP_PASSWORD
open http://localhost:8501
```

**Phone notifications (optional):** install the free [ntfy](https://ntfy.sh/) app,
subscribe to the exact `NTFY_TOPIC` you set, and prebuy will push you a note when a
classification finishes — so you can close the tab and still get the result.

**Free tier note:** both model slots default to `gemini-2.5-flash`, which has a
free quota. If you enable billing on your Google project, set
`LLM_MODEL_REASONING=gemini-2.5-pro` in `.env` for stronger classification/scoring.
prebuy automatically falls back to flash if the reasoning model is unavailable, and
retries on rate-limits.

---

## How AI is used

Every LLM call goes through one wrapper — `app/llm/client.py` (`Gemini.generate`) —
using the **`google-genai`** SDK in **structured-output mode**: each call passes a
Pydantic `response_schema`, so Gemini returns validated JSON, not free text.

**Models & routing** (`app/config.py`, `app/llm/client.py`)

| Slot | Default | Used for |
|------|---------|----------|
| `fast` | `gemini-2.5-flash` | intent detection, onboarding field extraction, possession extraction |
| `reasoning` | `gemini-2.5-flash` (set to `gemini-2.5-pro` if you have billing) | probe-question generation, **need/want classification**, priority scoring, expense proposals, calibration |

**Where AI runs, step by step**

1. **Onboarding extraction** (`prompts/onboarding_basic.md`, `onboarding_inventory.md`) —
   turns your free-text answers into structured profile + possessions.
2. **Expense proposals** (`onboarding_expenses.md`) — proposes calibrated monthly
   estimates with rationale; you confirm/edit/skip each (AI proposes, you decide).
3. **Intent detection** (`intake_intent.md`) — is this message a purchase request?
4. **Probing** (`probing.md`) — generates 3–5 questions that *reference what you
   already own* (not generic ones).
5. **Classification** (`classify.md`) — need vs want with chain-of-thought that
   cross-checks your justification against your profile; flags `justification_mismatch`
   when they don't add up.
6. **Priority scoring** (`priority.md`) — four 0–100 sub-scores (urgency, ROI,
   usage-fit, longevity).
7. **Calibration** (`calibration.md`) — when you override a verdict, it learns the
   marker phrase that explains the disagreement and feeds it back as a few-shot
   example into future classifications.

**Structured-output schemas** (`app/llm/schemas.py`): `BasicProfileExtraction`,
`PossessionsTurn`, `ExpenseProposalBatch`, `IntentExtraction`, `ProbeQuestions`,
`ClassificationResponse`, `PriorityScoresResponse`, `CalibrationDiff`.

**Guardrails (deliberate design choices)**

- **Money/score math is done in Python, never by the LLM.** The composite priority
  (`0.40·need_weight + 0.25·urgency + 0.20·roi + 0.15·usage_fit`) and the
  buy_now/wait/more_info recommendation are computed in `app/flows/orchestrator.py`,
  so they can't "drift". The LLM only supplies the sub-scores and the class.
- **AI output is always labelled** ("AI-generated — verify before acting") and is
  fully overridable; overrides are logged and used to improve calibration.
- **Anti-hallucination:** a system instruction tells the model never to invent
  facts; if the profile lacks information needed to decide, it returns
  `recommendation="more_info"` instead of guessing.
- **Cost visibility:** `app/llm/cost.py` tracks tokens and an estimated USD figure;
  a per-session call cap (`LLM_MAX_CALLS_PER_SESSION`, default 200) is a runaway-loop
  backstop.
- **Privacy:** your profile/purchases live only in local SQLite (`data/`, gitignored).
  The only data sent to Google is the prompt content for each call.

---

## Development

```bash
make venv     # one-time: create .venv and install runtime + dev deps
make test     # run pytest (Pass-1 synthetic tests; LLM fully mocked, no network)
make lint     # ruff check
make logs     # tail container logs
make backup   # safe SQLite snapshot to backups/ (keeps last 14)
make down     # stop the stack
```

The test suite mocks the LLM end-to-end, so it needs no API key and runs in CI.
A bounded **real**-API smoke test lives in `scripts/smoke_live.py` (run with
`RUN_LIVE_LLM=1`), used to verify live behaviour without spending much quota.

See **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** for the module map and request
lifecycle, and **[plan.md](plan.md)** for the original design document.

---

## Roadmap

- Remote access (a private tunnel so you can reach it from your phone) — see plan.md.
- Daily digest + nudges for high-priority needs left unactioned.
- Post-purchase "was it worth it?" follow-up to tune the priority weights.
- Optional manual spend import + variance alerts.

## License

MIT — see [LICENSE](LICENSE).
