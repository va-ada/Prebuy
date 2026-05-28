# Contributing

prebuy is a personal, single-user project, but PRs and issues are welcome.

## Setup

```bash
make venv     # create .venv + install runtime and dev deps
make test     # pytest (LLM mocked — no API key needed)
make lint     # ruff check
```

## Ground rules

- **Two-pass tests.** Every meaningful change ships with a Pass-1 (synthetic, mocked)
  test. The LLM is always mocked in `tests/` via `conftest.py`'s `ScriptedClient` —
  tests must never hit the network. Live behaviour is checked separately via
  `scripts/smoke_live.py` (`RUN_LIVE_LLM=1`).
- **Never commit secrets or real personal data.** `.env`, `data/`, and `*.db` are
  gitignored. `scripts/check_no_secrets.sh` runs before every commit/push and blocks
  secrets/PII; all sample data uses the fictional persona (see `docs/ARCHITECTURE.md`).
- **Keep money/score math in Python**, not the LLM (see the architecture doc).
- **Label AI output.** Anything model-generated shown to a user is marked
  "AI-generated — verify" and stays overridable.
- `ruff check app/ tests/ scripts/` and `pytest` must be green (CI enforces both).
