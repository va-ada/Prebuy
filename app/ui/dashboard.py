"""The single-page dashboard.

Renders, on one page:
  - Sidebar: the growing profile (Basic / Possessions / Expenses)
  - Onboarding: chat, plus the AI-proposes-confirm expense editor in EXPENSES
  - Done (normal use): purchase chat (intent → probes → verdict) + the live,
    composite-sorted priority list with per-item classification cards and actions

A single shared-password gate (app.ui.auth) wraps the whole page.
"""
from __future__ import annotations

import streamlit as st

from app.config import get_config
from app.db.repo import Repo
from app.flows.orchestrator import Orchestrator
from app.llm.client import Gemini, LLMError
from app.llm.cost import CostBudgetExceeded, CostTracker
from app.logging_setup import get_logger, setup_logging
from app.notify.ntfy import notify as _ntfy_notify
from app.ui.auth import require_password
from app.ui.components import (
    render_chat,
    render_expense_editor,
    render_priority_table,
    render_profile_sidebar,
)

setup_logging()
logger = get_logger(__name__)


@st.cache_resource
def _repo(db_path: str) -> Repo:
    return Repo(db_path)


@st.cache_resource
def _llm(api_key: str, model_reasoning: str, model_fast: str, max_calls: int) -> Gemini:
    return Gemini(
        api_key=api_key,
        model_reasoning=model_reasoning,
        model_fast=model_fast,
        cost_tracker=CostTracker(max_calls=max_calls),
    )


GREETING = (
    "Hi! I'm **prebuy** — I help you decide whether a purchase is a need or a want, "
    "*before* you spend. I need to learn about your current life first. "
    "Let's start with the basics: what's your name, and how old are you?"
)

DONE_GREETING = (
    "Onboarding's done ✅  Tell me what you're thinking of buying "
    "(e.g. _\"I want new running shoes\"_) and I'll ask a few quick questions, then "
    "classify it need vs want and slot it into your priority list."
)


def render() -> None:
    cfg = get_config()
    st.set_page_config(page_title="prebuy", page_icon="🛒", layout="wide")

    if not require_password(cfg.app_password):
        return

    repo = _repo(cfg.db_path)
    llm = _llm(cfg.gemini_api_key, cfg.llm_model_reasoning, cfg.llm_model_fast,
               cfg.llm_max_calls_per_session)

    def _notifier(user_id, kind, title, body, priority, tags):
        _ntfy_notify(repo, user_id, title=title, body=body, kind=kind,
                     server=cfg.ntfy_server, topic=cfg.ntfy_topic, priority=priority, tags=tags)

    orch = Orchestrator(repo=repo, llm=llm, notifier=_notifier)

    # ---- sidebar profile -----------------------------------------------------
    profile = orch.profile_summary()
    render_profile_sidebar(profile)
    if st.sidebar.button("Log out"):
        st.session_state["authed"] = False
        st.rerun()

    st.title("prebuy")
    section = orch.get_section()
    st.caption(f"section: **{section}**   ·   _AI-generated outputs are labelled and editable_")

    # ---- chat history (onboarding sections only; DONE renders its own) ------
    if section != "DONE":
        turns: list[dict] = []
        if orch.user_id is not None:
            rows = repo.get_conversation(orch.user_id, "onboarding")
            turns = [{"role": r.role, "content": r.content} for r in rows]
        if not turns and section == "BASIC":
            # No history yet — render the greeting as a single assistant message.
            turns = [{"role": "assistant", "content": GREETING}]
        render_chat(turns)

    # ---- expense editor (only in EXPENSES) ----------------------------------
    if section == "EXPENSES":
        if st.button("Skip expenses → start the advisor"):
            orch.finish_onboarding()
            st.rerun()
        if "expense_proposals" not in st.session_state:
            try:
                with st.spinner("Generating expense estimates from your profile…"):
                    batch = orch.generate_expense_proposals()
            except (LLMError, CostBudgetExceeded) as exc:
                st.error("Couldn't generate estimates right now (free-tier rate limit?). "
                         "Click *Skip expenses* above, or refresh to retry.")
                logger.warning("expense_gen_failed", extra={"error": type(exc).__name__})
                return
            st.session_state["expense_proposals"] = [
                p.model_dump() for p in batch.items
            ]
        proposals = st.session_state["expense_proposals"]
        decisions = render_expense_editor(proposals)
        if decisions is not None:
            n = orch.save_expense_decisions(decisions)
            logger.info("expenses_saved", extra={"rows": n})
            del st.session_state["expense_proposals"]
            st.success(f"Saved {n} expense rows. Onboarding complete.")
            st.rerun()
        return  # don't show chat input while in EXPENSES

    # ---- DONE: purchase advisor ---------------------------------------------
    if section == "DONE":
        # Finish any item left fully-probed but unclassified (tab closed / crash).
        try:
            with st.spinner("finishing up…"):
                orch.resume_if_complete()
        except (LLMError, CostBudgetExceeded) as exc:
            logger.warning("resume_failed", extra={"error": type(exc).__name__})

        # Purchase chat transcript.
        turns = []
        if orch.user_id is not None:
            rows = repo.get_conversation(orch.user_id, "purchase")
            turns = [{"role": r.role, "content": r.content} for r in rows]
        if not turns:
            turns = [{"role": "assistant", "content": DONE_GREETING}]
        render_chat(turns)

        # Live, composite-sorted priority list.
        pending = repo.get_pending_items_sorted(orch.user_id) if orch.user_id is not None else []
        render_priority_table(
            pending, repo, orch.record_override, orch.mark_purchased, orch.drop_item
        )

        # Chat input for new purchase intents / probe answers.
        user_msg = st.chat_input("what are you thinking of buying?")
        if user_msg:
            try:
                with st.spinner("thinking…"):
                    orch.handle_message(user_msg, session_id="purchase")
            except (LLMError, CostBudgetExceeded) as exc:
                st.error("AI is unavailable right now (free-tier rate limit?). "
                         "Give it a moment and try again.")
                logger.warning("purchase_turn_failed", extra={"error": type(exc).__name__})
            st.rerun()
        return

    # ---- onboarding chat input (BASIC / POSSESSIONS) ------------------------
    # Escape hatch: once the basics are in, never trap the user in setup.
    if section == "POSSESSIONS" and orch.user_id is not None:
        st.caption("Tell me what you already **own**, one item at a time — or skip ahead:")
        if st.button("✓ Done with setup → start the advisor", type="primary"):
            orch.finish_onboarding()
            st.rerun()

    user_msg = st.chat_input("type a message…")
    if user_msg:
        try:
            with st.spinner("thinking…"):
                result = orch.handle_message(user_msg, session_id="onboarding")
            logger.info(
                "onboarding_turn",
                extra={"section": result.section, "section_changed": result.section_changed},
            )
        except (LLMError, CostBudgetExceeded) as exc:
            st.error("AI is busy (free-tier rate limit?). Wait a moment and resend — "
                     "or click *Done with setup* to skip ahead.")
            logger.warning("onboarding_turn_failed", extra={"error": type(exc).__name__})
        st.rerun()
