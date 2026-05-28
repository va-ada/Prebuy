"""Reusable Streamlit components — chat bubble, profile sidebar, expense editor."""
from __future__ import annotations

from typing import Any

import streamlit as st


def render_chat(turns: list[dict[str, Any]]) -> None:
    """`turns` is a list of dicts with keys `role` ('user' | 'assistant') and `content`.
    System turns (used as section markers) are not displayed."""
    for t in turns:
        if t.get("role") == "system":
            continue
        with st.chat_message(t["role"]):
            st.markdown(t["content"])


def render_profile_sidebar(profile: dict[str, Any]) -> None:
    """Growing-profile sidebar — collapsible sections for Basic / Possessions / Expenses."""
    user = profile.get("user") or {}
    possessions = profile.get("possessions") or []
    expenses = profile.get("expenses") or []

    with st.sidebar:
        st.header("Profile")
        st.caption("AI-extracted — verify and edit anywhere this icon appears  ✏️")

        with st.expander("Basic", expanded=not user):
            if not user:
                st.write("_(empty — onboarding will fill this in)_")
            else:
                for k in (
                    "name", "age", "height_cm", "occupation", "institution",
                    "city", "locality", "residence_type",
                ):
                    v = user.get(k)
                    if v is not None:
                        st.markdown(f"**{k}** — {v}")

        with st.expander(f"Possessions ({len(possessions)})", expanded=False):
            if not possessions:
                st.write("_(empty)_")
            else:
                by_cat: dict[str, list] = {}
                for p in possessions:
                    by_cat.setdefault(p["category"], []).append(p)
                for cat, items in sorted(by_cat.items()):
                    st.markdown(f"**{cat}**")
                    for p in items:
                        line = p.get("label") or "_(unlabelled)_"
                        if p.get("condition"):
                            line += f" — {p['condition']}"
                        if p.get("age_months"):
                            line += f", {p['age_months']}mo old"
                        st.markdown(f"- {line}")

        with st.expander(f"Expenses ({len(expenses)})", expanded=False):
            if not expenses:
                st.write("_(empty)_")
            else:
                for e in expenses:
                    val = e.get("user_confirmed_value")
                    display = f"₹{val}/{e.get('period', 'monthly')}" if val is not None else \
                              f"₹{e.get('ai_estimate_min', 0)}–{e.get('ai_estimate_max', 0)} _(ai)_"
                    st.markdown(f"**{e['category']}** — {display}")


def render_expense_editor(proposals: list[dict[str, Any]], key_prefix: str = "exp") -> list[dict[str, Any]] | None:
    """AI-proposes-then-user-confirms editor. Returns the list of decisions when
    the user clicks "Save and continue", else None.

    Each row is editable: numeric value (defaults to midpoint), or N/A toggle.
    """
    st.subheader("Expense estimates — confirm or edit")
    st.caption(
        "I generated these from your profile. The numbers are AI estimates — "
        "edit any to your actual spend, or mark N/A. Click _Save and continue_ when done."
    )

    decisions: list[dict[str, Any]] = []
    for i, p in enumerate(proposals):
        cat = p["category"]
        col1, col2, col3, col4 = st.columns([3, 3, 1, 4])
        with col1:
            st.markdown(f"**{cat}**")
            st.caption(f"_ai: ₹{p['min_inr']}–₹{p['max_inr']} ({p['confidence']})_")
        with col2:
            midpoint = int(round((p["min_inr"] + p["max_inr"]) / 2))
            value = st.number_input(
                "₹/month",
                min_value=0,
                value=midpoint,
                step=100,
                key=f"{key_prefix}_value_{i}",
                label_visibility="collapsed",
            )
        with col3:
            na = st.checkbox("N/A", key=f"{key_prefix}_na_{i}")
        with col4:
            st.caption(p["rationale"])

        if na:
            decisions.append({
                "category": cat,
                "ai_estimate_min": p["min_inr"],
                "ai_estimate_max": p["max_inr"],
                "ai_rationale": p["rationale"],
                "user_confirmed_value": None,
                "source": "not_applicable",
            })
        else:
            source = "user_confirmed" if value != int(round((p["min_inr"] + p["max_inr"]) / 2)) else "ai_proposed"
            decisions.append({
                "category": cat,
                "ai_estimate_min": p["min_inr"],
                "ai_estimate_max": p["max_inr"],
                "ai_rationale": p["rationale"],
                "user_confirmed_value": int(value),
                "source": source,
            })

    # Free-text additions
    extra = st.text_area(
        "Anything we missed? (e.g. '₹500/month gym whey scoop, ₹1500 anime merch')",
        key=f"{key_prefix}_extras",
        height=70,
    )
    extras_parsed: list[dict[str, Any]] = []
    if extra and extra.strip():
        # naive parse — flow layer can use an LLM to refine later
        for line in extra.splitlines():
            line = line.strip()
            if not line:
                continue
            extras_parsed.append({
                "category": "user_added_other",
                "ai_estimate_min": None,
                "ai_estimate_max": None,
                "ai_rationale": None,
                "user_confirmed_value": None,
                "user_notes": line,
                "source": "user_added",
            })

    submitted = st.button("Save and continue", type="primary", key=f"{key_prefix}_submit")
    if submitted:
        return decisions + extras_parsed
    return None


def render_classification_card(item_id, name, classification, score, on_override) -> None:
    """One purchase's verdict: class badge, confidence, recommendation, flags, the AI
    reasoning, and an 'I disagree' override. `classification` is a ClassificationRow,
    `score` a PriorityScore | None. No expanders here — the caller may already be inside
    one (Streamlit forbids nesting). `on_override(classification_id, new_class, reason,
    item_id)`."""
    cls = classification.classification
    badge = "🟢 **NEED**" if cls == "need" else "🟡 **WANT**"
    conf = int(round(classification.confidence * 100))
    cols = st.columns(3)
    cols[0].markdown(f"Class\n\n{badge}")
    cols[1].markdown(f"Confidence\n\n**{conf}%**")
    if score is not None:
        cols[2].markdown(f"Priority\n\n**{score.composite}/100**")

    st.markdown(f"**Recommendation:** `{classification.recommendation}`")
    if classification.flags:
        st.warning("⚠️ " + " · ".join(classification.flags))
    st.markdown(f"**Why (AI reasoning):** {classification.reasoning or '_n/a_'}")
    if score is not None:
        st.caption(
            f"sub-scores — urgency {score.urgency} · roi {score.roi} · "
            f"usage_fit {score.usage_fit} · longevity {score.longevity} · "
            f"need_weight {score.need_weight}"
        )
    st.caption("AI-generated — verify before acting.")

    st.markdown("**Disagree?** Pick the correct class + a one-line reason:")
    oc = st.columns([1, 2, 1])
    new_class = oc[0].radio(
        "class", ["need", "want"], horizontal=True,
        key=f"ovr_class_{classification.id}", label_visibility="collapsed",
    )
    reason = oc[1].text_input(
        "reason", key=f"ovr_reason_{classification.id}",
        label_visibility="collapsed", placeholder="why do you disagree?",
    )
    if oc[2].button("Submit", key=f"ovr_btn_{classification.id}"):
        if reason.strip():
            on_override(classification.id, new_class, reason.strip(), item_id)
            st.rerun()
        else:
            st.warning("Add a one-line reason so prebuy can learn from it.")


def render_priority_table(rows, repo, on_override, on_purchased, on_drop) -> None:
    """Live, composite-sorted list of pending purchases. Each row expands to its full
    classification card + Mark purchased / Drop actions. `rows` are dicts from
    repo.get_pending_items_sorted()."""
    st.subheader("Priority list")
    st.caption("Sorted by composite priority (0–100). AI-generated — verify before acting.")
    if not rows:
        st.info("No pending items yet — tell me what you're considering buying above.")
        return

    header = st.columns([0.5, 3, 1.3, 1, 1.6])
    for col, label in zip(header, ["#", "item", "class", "score", "recommendation"], strict=True):
        col.markdown(f"**{label}**")

    for i, r in enumerate(rows, 1):
        cls = r.get("class_")
        composite = r.get("composite")
        badge = {"need": "🟢 need", "want": "🟡 want"}.get(cls, "⏳ probing")
        cols = st.columns([0.5, 3, 1.3, 1, 1.6])
        cols[0].markdown(str(i))
        cols[1].markdown(f"**{r['name']}**")
        cols[2].markdown(badge)
        cols[3].markdown("—" if composite is None else f"**{composite}**")
        cols[4].markdown(f"`{r.get('recommendation') or '—'}`")

        with st.expander(f"details + actions — {r['name']}"):
            classification = repo.get_latest_classification(r["id"])
            score = repo.get_latest_priority_score(r["id"])
            if classification is not None:
                render_classification_card(r["id"], r["name"], classification, score, on_override)
            else:
                st.caption("Still gathering info — answer the questions in the chat above.")
            act = st.columns(2)
            if act[0].button("✅ Mark purchased", key=f"buy_{r['id']}"):
                on_purchased(r["id"])
                st.rerun()
            if act[1].button("🗑 Drop", key=f"drop_{r['id']}"):
                on_drop(r["id"])
                st.rerun()
