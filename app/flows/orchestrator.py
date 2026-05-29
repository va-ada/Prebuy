"""The single entry-point the UI calls. Dispatches to onboarding handlers for
GREET / BASIC / POSSESSIONS sections, and exposes one-shot helpers for the
EXPENSES section (which is form-driven, not chat-driven).

Section detection is data-driven: we look at what's in the DB rather than
keeping a separate "current section" row.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from app.db.models import (
    ClassificationRow,
    ConversationTurn,
    ExpenseEstimate,
    Item,
    Override,
    Possession,
    PriorityScore,
    Probe,
    TalkPattern,
    User,
)
from app.db.repo import Repo
from app.llm.client import Gemini
from app.llm.schemas import (
    BasicProfileExtraction,
    CalibrationDiff,
    ClassificationResponse,
    ExpenseProposalBatch,
    IntentExtraction,
    PossessionsTurn,
    PriorityScoresResponse,
    ProbeQuestions,
)
from app.logging_setup import get_logger

logger = get_logger(__name__)

# Sections, in order.
SECTIONS = ("BASIC", "POSSESSIONS", "EXPENSES", "DONE")

# Fields that must be populated before BASIC is considered done.
REQUIRED_BASIC_FIELDS: tuple[str, ...] = ("name", "age", "city", "residence_type")

# The fixed list of expense categories prebuy proposes during onboarding.
EXPENSE_CATEGORIES = (
    "food_mess",
    "food_outside",
    "transport",
    "prints_assignments",
    "books_supplies",
    "outings_with_friends",
    "mobile_recharge",
    "subscriptions_total",
    "personal_care",
    "clothing_replacements",
    "electronics_misc",
    "gifts_festivals_buffer",
    "savings_target",
)

# Words that mean "nothing (more) to add" during POSSESSIONS — the zero-extraction
# guard uses these so it doesn't nag the user when they're signalling completion.
POSSESSIONS_DONE_WORDS = frozenset({
    "done", "skip", "none", "no", "nothing", "that's it", "thats it",
    "that's all", "thats all", "na", "n/a",
})

# ---- purchase-flow constants -------------------------------------------------
# Separate conversation-log id for post-onboarding purchase chat.
PURCHASE_SESSION = "purchase"

# Always asked last, so the classifier always has a stated justification to test.
JUSTIFICATION_PROBE = "In one line, why do you want this?"

# Composite priority weights (sum to 1.0). `longevity` is scored + stored but is
# intentionally NOT part of the composite in v1. Tunable later (v4).
PRIORITY_WEIGHTS = {"need_weight": 0.40, "urgency": 0.25, "roi": 0.20, "usage_fit": 0.15}

# Keyword → POSSESSIONS category. First match wins, so order matters (earbuds
# before phone so "earphone" doesn't match "phone"; "macbook" before "book").
# None when nothing matches — the prompts then reason without a forced category.
CATEGORY_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("laptop", "laptop"), ("macbook", "laptop"), ("notebook", "laptop"),
    ("airpod", "earbuds"), ("earbud", "earbuds"), ("earphone", "earbuds"),
    ("headphone", "earbuds"), ("buds", "earbuds"),
    ("iphone", "phone"), ("smartphone", "phone"), ("android", "phone"), ("phone", "phone"),
    ("smartwatch", "watch"), ("watch", "watch"),
    ("ipad", "tablet"), ("tablet", "tablet"),
    ("backpack", "bag"), ("bag", "bag"),
    ("sneaker", "footwear"), ("shoe", "footwear"), ("footwear", "footwear"),
    ("sandal", "footwear"), ("boot", "footwear"),
    ("textbook", "books_current_sem"), ("book", "books_current_sem"),
    ("netflix", "subscriptions"), ("spotify", "subscriptions"),
    ("subscription", "subscriptions"), ("prime", "subscriptions"),
    ("kurta", "wardrobe"), ("shirt", "wardrobe"), ("jeans", "wardrobe"),
    ("jacket", "wardrobe"), ("clothes", "wardrobe"),
    ("metro", "transport"), ("scooter", "transport"), ("cycle", "transport"),
    ("bike", "transport"),
)


@dataclass
class HandlerResult:
    assistant_message: str
    section: str
    section_changed: bool = False
    extracted: dict[str, Any] | None = None


class Orchestrator:
    def __init__(self, repo: Repo, llm: Gemini, notifier: Any = None):
        self.repo = repo
        self.llm = llm
        # Optional callable(user_id, kind, title, body, priority, tags) for push
        # notifications. None → notifications are skipped (e.g. in most unit tests).
        self.notifier = notifier

    # ---------------------------------------------------------- section state --
    @property
    def user(self) -> User | None:
        users = self.repo.list_users()
        return users[0] if users else None

    @property
    def user_id(self) -> int | None:
        u = self.user
        return u.id if u else None

    def _section_marked_complete(self, user_id: int, section: str) -> bool:
        rows = self.repo.execute(
            "SELECT 1 FROM conversations WHERE user_id = ? AND role = 'system' AND content = ? LIMIT 1",
            (user_id, f"{section}_COMPLETE"),
        ).fetchall()
        return len(rows) > 0

    def _mark_section_complete(self, user_id: int, session_id: str, section: str) -> None:
        # Insert a sentinel system turn so we can detect this section as done
        # across session restarts.
        max_idx_row = self.repo.execute(
            "SELECT COALESCE(MAX(turn_index), -1) FROM conversations WHERE user_id = ? AND session_id = ?",
            (user_id, session_id),
        ).fetchone()
        next_idx = (max_idx_row[0] if max_idx_row else -1) + 1
        self.repo.add_conversation_turn(ConversationTurn(
            user_id=user_id,
            session_id=session_id,
            role="system",
            content=f"{section}_COMPLETE",
            turn_index=next_idx,
        ))

    def _basic_required_met(self, user: User) -> bool:
        return all(getattr(user, f, None) is not None for f in REQUIRED_BASIC_FIELDS)

    def get_section(self) -> str:
        user = self.user
        if not user:
            return "BASIC"  # GREET collapses into BASIC; the UI shows an initial greeting itself.
        if not self._basic_required_met(user):
            return "BASIC"
        if not self._section_marked_complete(user.id, "POSSESSIONS"):  # type: ignore[arg-type]
            return "POSSESSIONS"
        if not self._section_marked_complete(user.id, "EXPENSES"):  # type: ignore[arg-type]
            return "EXPENSES"
        return "DONE"

    def finish_onboarding(self) -> bool:
        """Escape hatch: mark POSSESSIONS + EXPENSES complete so the user can jump
        straight to the advisor without grinding through every setup question.
        Requires BASIC to be done. Returns True once onboarding is complete."""
        user = self.user
        if user is None or not self._basic_required_met(user):
            return False
        for section in ("POSSESSIONS", "EXPENSES"):
            if not self._section_marked_complete(user.id, section):  # type: ignore[arg-type]
                self._mark_section_complete(user.id, "onboarding", section)  # type: ignore[arg-type]
        return True

    # -------------------------------------------------------- chat dispatcher --
    def handle_message(self, content: str, session_id: str = "onboarding") -> HandlerResult:
        section = self.get_section()
        user_existed_before = self.user_id is not None
        # Record the user turn first so the convo log is always linear.
        if user_existed_before:
            self._append_turn(session_id, "user", content)

        if section == "BASIC":
            result = self._handle_basic(content, session_id)
        elif section == "POSSESSIONS":
            result = self._handle_possessions(content, session_id)
        elif section == "EXPENSES":
            result = HandlerResult(
                assistant_message=(
                    "I've prepared expense estimates for you to review in the panel "
                    "below — confirm or edit each row, then submit."
                ),
                section="EXPENSES",
            )
        else:
            result = self._handle_purchase(content, session_id)

        # If the BASIC handler just created the user, the original user message
        # wasn't logged at the top of this function (user_id was None then).
        # Backfill it now so the conversation log starts with the user turn.
        if (not user_existed_before) and self.user_id is not None:
            self._insert_user_turn_at_front(session_id, content)

        if self.user_id is not None:
            self._append_turn(session_id, "assistant", result.assistant_message,
                              intent=result.section)
        return result

    def _insert_user_turn_at_front(self, session_id: str, content: str) -> None:
        """Insert a user turn at turn_index=0, shifting any existing turns up.
        Used only when the user was created during the same handler call that
        also wrote system/assistant turns."""
        assert self.user_id is not None
        # Shift existing turns up by 1.
        self.repo.execute(
            """
            UPDATE conversations
            SET turn_index = turn_index + 1
            WHERE user_id = ? AND session_id = ?
            """,
            (self.user_id, session_id),
        )
        self.repo.add_conversation_turn(ConversationTurn(
            user_id=self.user_id,
            session_id=session_id,
            role="user",
            content=content,
            turn_index=0,
        ))

    def _append_turn(self, session_id: str, role: str, content: str, intent: str | None = None) -> None:
        user_id = self.user_id
        if user_id is None:
            return
        max_idx_row = self.repo.execute(
            "SELECT COALESCE(MAX(turn_index), -1) FROM conversations WHERE user_id = ? AND session_id = ?",
            (user_id, session_id),
        ).fetchone()
        next_idx = (max_idx_row[0] if max_idx_row else -1) + 1
        self.repo.add_conversation_turn(ConversationTurn(
            user_id=user_id,
            session_id=session_id,
            role=role,  # type: ignore[arg-type]
            content=content,
            intent=intent,
            turn_index=next_idx,
        ))

    # ---------------------------------------------------------------- BASIC --
    def _handle_basic(self, content: str, session_id: str) -> HandlerResult:
        already_known: dict[str, Any] = {}
        if self.user:
            already_known = self.user.model_dump(exclude_none=True, exclude={"id", "created_at", "updated_at"})

        prompt = self.llm.render_prompt(
            "onboarding_basic",
            already_known_json=json.dumps(already_known, ensure_ascii=False),
            last_user_message=content,
        )
        extraction = self.llm.generate(
            prompt, model="fast", response_schema=BasicProfileExtraction
        )

        # Persist any newly extracted fields.
        new_data = {
            k: v for k, v in extraction.model_dump().items()
            if k not in {"next_question", "section_complete"} and v is not None
        }
        # `sem` lives in users.occupation/institution context for v1 — we capture it
        # into occupation as a sentence if both occupation and sem are set.
        sem = new_data.pop("sem", None)
        if not self.user:
            if "name" not in new_data:
                # We can't create a user without at least a name. Ask again.
                return HandlerResult(
                    assistant_message=extraction.next_question or "What's your name?",
                    section="BASIC",
                )
            initial = {f: new_data.get(f) for f in
                       ("name", "age", "height_cm", "occupation", "institution",
                        "city", "locality", "residence_type")}
            user = self.repo.create_user(User(**initial))
            if sem is not None:
                # Update with sem appended to occupation
                occ = user.occupation or ""
                user.occupation = (occ + f" sem {sem}").strip() if occ else f"sem {sem}"
                self.repo.update_user(user)
        else:
            user = self.user
            updated = False
            for field, val in new_data.items():
                if val is None:
                    continue
                cur = getattr(user, field, None)
                if cur is None:
                    setattr(user, field, val)
                    updated = True
            if sem is not None and "sem" not in (user.occupation or ""):
                occ = user.occupation or ""
                user.occupation = (occ + f" sem {sem}").strip() if occ else f"sem {sem}"
                updated = True
            if updated:
                self.repo.update_user(user)

        # Section transition signal.
        if extraction.section_complete and self._basic_required_met(self.repo.get_user(user.id)):  # type: ignore[arg-type]
            self._mark_section_complete(user.id, session_id, "BASIC")  # type: ignore[arg-type]
            return HandlerResult(
                assistant_message=(
                    extraction.next_question
                    + "  Now let's talk about your stuff — what laptop do you use?"
                ),
                section="POSSESSIONS",
                section_changed=True,
                extracted=new_data,
            )

        return HandlerResult(
            assistant_message=extraction.next_question,
            section="BASIC",
            extracted=new_data,
        )

    # ---------------------------------------------------------- POSSESSIONS --
    def _handle_possessions(self, content: str, session_id: str) -> HandlerResult:
        assert self.user_id is not None
        basic = self.user.model_dump(exclude_none=True, exclude={"id", "created_at", "updated_at"})  # type: ignore[union-attr]
        existing = [p.model_dump(exclude_none=True, exclude={"id", "created_at", "updated_at"})
                    for p in self.repo.get_possessions(self.user_id)]

        prompt = self.llm.render_prompt(
            "onboarding_inventory",
            basic_profile_json=json.dumps(basic, ensure_ascii=False),
            possessions_json=json.dumps(existing, ensure_ascii=False),
            last_user_message=content,
        )
        turn = self.llm.generate(
            prompt, model="fast", response_schema=PossessionsTurn
        )

        new_extracted = []
        for item in turn.new_possessions:
            p = self.repo.add_possession(Possession(
                user_id=self.user_id,
                category=item.category,
                label=item.label,
                details={"notes": item.notes} if item.notes else None,
                condition=item.condition,
                age_months=item.age_months,
            ))
            new_extracted.append(p.model_dump(exclude_none=True,
                                              exclude={"created_at", "updated_at"}))

        # Zero-result guard: the user said something substantive but nothing was
        # extracted (terse phrasing can confuse the model). Re-ask rather than
        # silently advancing or dropping the turn.
        if (not turn.new_possessions and not turn.section_complete
                and len(content.strip()) >= 2
                and content.strip().lower() not in POSSESSIONS_DONE_WORDS):
            return HandlerResult(
                assistant_message=(
                    "I didn't quite catch a specific item there — could you name the "
                    "product and brand? e.g. 'MacBook Pro M1' or 'OnePlus Nord'."
                ),
                section="POSSESSIONS",
                extracted={"possessions": []},
            )

        if turn.section_complete:
            self._mark_section_complete(self.user_id, session_id, "POSSESSIONS")
            return HandlerResult(
                assistant_message=(
                    turn.next_category_question
                    + "  Great — next I'll propose monthly expense estimates based on "
                    "what you've told me. Review them in the panel that's about to appear."
                ),
                section="EXPENSES",
                section_changed=True,
                extracted={"possessions": new_extracted},
            )
        return HandlerResult(
            assistant_message=turn.next_category_question,
            section="POSSESSIONS",
            extracted={"possessions": new_extracted},
        )

    # ------------------------------------------------------------- EXPENSES --
    def generate_expense_proposals(self) -> ExpenseProposalBatch:
        """One-shot batch generation. Called once when entering EXPENSES."""
        assert self.user_id is not None
        basic = self.user.model_dump(exclude_none=True, exclude={"id", "created_at", "updated_at"})  # type: ignore[union-attr]
        possessions = [p.model_dump(exclude_none=True, exclude={"id", "user_id", "created_at", "updated_at"})
                       for p in self.repo.get_possessions(self.user_id)]
        prompt = self.llm.render_prompt(
            "onboarding_expenses",
            basic_profile_json=json.dumps(basic, ensure_ascii=False),
            possessions_json=json.dumps(possessions, ensure_ascii=False),
        )
        batch = self.llm.generate(
            prompt, model="reasoning", response_schema=ExpenseProposalBatch
        )
        return batch

    def save_expense_decisions(
        self, decisions: list[dict[str, Any]], session_id: str = "onboarding"
    ) -> int:
        """`decisions` is a list of dicts with keys:
            category, ai_estimate_min, ai_estimate_max, ai_rationale,
            user_confirmed_value (int or None), source.

        `source` ∈ ai_proposed | user_confirmed | user_added | not_applicable.

        Returns the number of rows written.
        """
        assert self.user_id is not None
        written = 0
        for d in decisions:
            self.repo.add_expense_estimate(ExpenseEstimate(
                user_id=self.user_id,
                category=d["category"],
                ai_estimate_min=d.get("ai_estimate_min"),
                ai_estimate_max=d.get("ai_estimate_max"),
                ai_rationale=d.get("ai_rationale"),
                user_confirmed_value=d.get("user_confirmed_value"),
                user_notes=d.get("user_notes"),
                source=d["source"],
            ))
            written += 1
        self._mark_section_complete(self.user_id, session_id, "EXPENSES")
        return written

    # ---------------------------------------------------------------- DONE --
    def profile_summary(self) -> dict[str, Any]:
        if self.user_id is None:
            return {}
        return self.repo.get_full_profile(self.user_id)

    # =====================================================================
    #  PURCHASE FLOW  (post-onboarding: intent → probe → classify → rank)
    #  State is DB-derived (an item in status='probing' + its probe rows),
    #  mirroring onboarding, so it survives reruns / tab-closes / crashes.
    # =====================================================================

    # ---- pure helpers (no LLM, no DB) — unit-tested directly --------------
    @staticmethod
    def _compute_recommendation(resp: ClassificationResponse) -> str:
        """Deterministic recommendation from (class, confidence, flags).
        We compute this in Python rather than trust the LLM's field, so it can't
        drift from the stated rules (classify.md)."""
        has_flags = bool(resp.flags)
        if resp.class_ == "need" and resp.confidence >= 0.7 and not has_flags:
            return "buy_now"
        if resp.class_ == "need":
            return "more_info"
        return "wait"

    @staticmethod
    def _compute_priority(
        classification: str, confidence: float, scores: PriorityScoresResponse
    ) -> tuple[int, int]:
        """Return (need_weight, composite), both 0..100. All money/score math is
        done here in Python — never asked of the LLM."""
        need_weight = 100 if classification == "need" else round(25 * confidence)
        w = PRIORITY_WEIGHTS
        composite = round(
            w["need_weight"] * need_weight
            + w["urgency"] * scores.urgency
            + w["roi"] * scores.roi
            + w["usage_fit"] * scores.usage_fit
        )
        return max(0, min(100, need_weight)), max(0, min(100, composite))

    @staticmethod
    def _map_category(name: str, raw: str) -> str | None:
        text = f"{name} {raw}".lower()
        for keyword, category in CATEGORY_KEYWORDS:
            if keyword in text:
                return category
        return None

    def _next_unanswered_probe(self, item_id: int) -> Probe | None:
        for p in self.repo.get_probes(item_id):
            if p.answer is None:
                return p
        return None

    def _probe_progress(self, item_id: int) -> tuple[int, int]:
        """(1-based index of the next question, total questions). Only meaningful
        while at least one probe is still unanswered."""
        probes = self.repo.get_probes(item_id)
        answered = sum(1 for p in probes if p.answer is not None)
        return answered + 1, len(probes)

    @staticmethod
    def _compose_probe_prompt(question: str, index: int, total: int) -> str:
        return (
            f"**({index}/{total})** {question}\n\n"
            "_Answer in your own words, or type 'skip' / 'idk'._"
        )

    # ---- state lookup ----------------------------------------------------
    def get_active_item(self) -> Item | None:
        """The single item still being probed, if any. Drives post-onboarding routing."""
        if self.user_id is None:
            return None
        row = self.repo.execute(
            "SELECT * FROM items WHERE user_id = ? AND status = 'probing' "
            "ORDER BY id DESC LIMIT 1",
            (self.user_id,),
        ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["dirty"] = bool(d["dirty"])
        return Item(**d)

    # ---- dispatch --------------------------------------------------------
    def _handle_purchase(self, content: str, session_id: str) -> HandlerResult:
        item = self.get_active_item()
        if item is not None:
            return self._handle_probe_answer(item, content, session_id)
        return self._handle_intent(content, session_id)

    # ---- intent → item + probes -----------------------------------------
    def _detect_intent(self, content: str) -> IntentExtraction:
        prompt = self.llm.render_prompt("intake_intent", last_user_message=content)
        return self.llm.generate(prompt, model="fast", response_schema=IntentExtraction)

    def _handle_intent(self, content: str, session_id: str) -> HandlerResult:
        intent = self._detect_intent(content)
        if intent.intent != "purchase_request":
            return HandlerResult(
                assistant_message=(
                    "I'm here to help with purchase decisions — tell me what you're "
                    "thinking of buying and I'll dig into whether it's a need or a want."
                ),
                section="DONE",
            )
        name = (intent.item or content).strip()
        category = self._map_category(name, content)
        item = self.repo.add_item(Item(
            user_id=self.user_id, name=name, category=category,
            raw_request=content, status="probing",
        ))
        # If probe generation fails (e.g. rate limit), don't leave a half-created
        # item lingering as 'probing' with no questions — drop it and re-raise so
        # the UI shows a retry and the next attempt starts clean.
        try:
            self._ensure_probes(item)
        except Exception:
            self.repo.update_item_status(item.id, "dropped")  # type: ignore[arg-type]
            raise
        nxt = self._next_unanswered_probe(item.id)  # type: ignore[arg-type]
        idx, total = self._probe_progress(item.id)  # type: ignore[arg-type]
        lead = f"Got it — a few quick questions about **{name}** before I weigh in.\n\n"
        return HandlerResult(
            assistant_message=lead + self._compose_probe_prompt(nxt.question, idx, total),  # type: ignore[union-attr]
            section="DONE",
            extracted={"item_id": item.id, "intent": "purchase_request"},
        )

    def _ensure_probes(self, item: Item) -> list[Probe]:
        """Generate probe questions once (guarded), persisting each as an unanswered
        probe row. Re-runs are no-ops, so a rerun never re-calls the LLM."""
        existing = self.repo.get_probes(item.id)  # type: ignore[arg-type]
        if existing:
            return existing
        profile = self.repo.get_full_profile(self.user_id)  # type: ignore[arg-type]
        inventory: list[dict[str, Any]] = []
        if item.category:
            inventory = [
                p.model_dump(exclude_none=True, exclude={"id", "user_id", "created_at", "updated_at"})
                for p in self.repo.get_inventory_for_category(self.user_id, item.category)  # type: ignore[arg-type]
            ]
        prompt = self.llm.render_prompt(
            "probing",
            profile_snapshot_json=json.dumps(profile, ensure_ascii=False),
            item=item.name,
            category=item.category or "",
            raw_request=item.raw_request or "",
            inventory_json=json.dumps(inventory, ensure_ascii=False),
        )
        pq = self.llm.generate(prompt, model="reasoning", response_schema=ProbeQuestions)
        for q in pq.questions:
            self.repo.add_probe(Probe(item_id=item.id, question=q))  # type: ignore[arg-type]
        # Fixed final probe → guarantees a stated justification for the classifier.
        self.repo.add_probe(Probe(item_id=item.id, question=JUSTIFICATION_PROBE))  # type: ignore[arg-type]
        return self.repo.get_probes(item.id)  # type: ignore[arg-type]

    def _handle_probe_answer(self, item: Item, content: str, session_id: str) -> HandlerResult:
        self._ensure_probes(item)  # covers a crash before probes were generated
        pending = self._next_unanswered_probe(item.id)  # type: ignore[arg-type]
        if pending is not None:
            self.repo.update_probe_answer(pending.id, content)  # verbatim (skip/idk preserved)
            nxt = self._next_unanswered_probe(item.id)  # type: ignore[arg-type]
            if nxt is not None:
                idx, total = self._probe_progress(item.id)  # type: ignore[arg-type]
                return HandlerResult(
                    assistant_message=self._compose_probe_prompt(nxt.question, idx, total),
                    section="DONE",
                )
        return self._finalize_item(item, session_id)

    # ---- classify + score + finalize ------------------------------------
    def _classify_item(self, item: Item) -> ClassificationRow:
        profile = self.repo.get_full_profile(self.user_id)  # type: ignore[arg-type]
        probes = self.repo.get_probes(item.id)  # type: ignore[arg-type]
        probes_json = json.dumps([{"q": p.question, "a": p.answer} for p in probes], ensure_ascii=False)
        stated = ""
        for p in reversed(probes):
            if p.question == JUSTIFICATION_PROBE and p.answer:
                stated = p.answer
                break
        if not stated and probes and probes[-1].answer:
            stated = probes[-1].answer
        talk = self.repo.get_talk_patterns(self.user_id, item.category)[-5:]  # type: ignore[arg-type]
        talk_json = json.dumps(
            [{"marker_phrase": t.marker_phrase, "expected_class": t.expected_class, "note": t.note}
             for t in talk],
            ensure_ascii=False,
        )
        prompt = self.llm.render_prompt(
            "classify",
            profile_snapshot_json=json.dumps(profile, ensure_ascii=False),
            item=item.name,
            category=item.category or "",
            probes_json=probes_json,
            stated_justification=stated,
            talk_patterns_json=talk_json,
        )
        resp = self.llm.generate(prompt, model="reasoning", response_schema=ClassificationResponse)
        return self.repo.add_classification(ClassificationRow(
            item_id=item.id,
            classification=resp.class_,
            confidence=resp.confidence,
            reasoning=resp.reasoning,
            flags=resp.flags,
            recommendation=self._compute_recommendation(resp),
            model=self.llm._model_reasoning,
        ))

    def _score_item(self, item: Item, classification: ClassificationRow) -> PriorityScore:
        profile = self.repo.get_full_profile(self.user_id)  # type: ignore[arg-type]
        probes = self.repo.get_probes(item.id)  # type: ignore[arg-type]
        probes_json = json.dumps([{"q": p.question, "a": p.answer} for p in probes], ensure_ascii=False)
        prompt = self.llm.render_prompt(
            "priority",
            profile_snapshot_json=json.dumps(profile, ensure_ascii=False),
            item=item.name,
            category=item.category or "",
            classification=classification.classification,
            confidence=f"{classification.confidence:.2f}",
            probes_json=probes_json,
        )
        resp = self.llm.generate(prompt, model="reasoning", response_schema=PriorityScoresResponse)
        need_weight, composite = self._compute_priority(
            classification.classification, classification.confidence, resp
        )
        return self.repo.add_priority_score(PriorityScore(
            item_id=item.id,
            urgency=resp.urgency, roi=resp.roi, usage_fit=resp.usage_fit, longevity=resp.longevity,
            need_weight=need_weight, composite=composite, reasoning=resp.reasoning,
        ))

    def _finalize_item(self, item: Item, session_id: str) -> HandlerResult:
        # Reuse any rows a previous (crashed) attempt already wrote — keeps a resume
        # cheap and idempotent. Status flips to 'classified' only after both succeed.
        classification = self.repo.get_latest_classification(item.id) or self._classify_item(item)  # type: ignore[arg-type]
        score = self.repo.get_latest_priority_score(item.id) or self._score_item(item, classification)  # type: ignore[arg-type]
        self.repo.update_item_status(item.id, "classified")  # type: ignore[arg-type]
        self.repo.mark_item_clean(item.id)  # type: ignore[arg-type]

        need = classification.classification == "need"
        self._fire_notification(
            kind="classification_complete",
            title=f"Classified: {item.name}",
            body=(f"{classification.classification} · priority {score.composite}/100 "
                  f"· {classification.recommendation}"),
            tags=["white_check_mark"] if need else ["thought_balloon"],
        )
        if need and score.composite >= 80:
            self._fire_notification(
                kind="high_priority_need",
                title="High-priority need",
                body=f"{item.name} — priority {score.composite}/100",
                priority="high",
                tags=["rotating_light"],
            )

        conf_pct = round(classification.confidence * 100)
        msg = (
            f"I've classified **{item.name}** as **{classification.classification.upper()}** "
            f"(confidence {conf_pct}%, priority **{score.composite}/100** → "
            f"`{classification.recommendation}`). See the card and the priority list below.  "
            f"_AI-generated — verify before acting._"
        )
        return HandlerResult(
            assistant_message=msg,
            section="DONE",
            extracted={"item_id": item.id, "classification_id": classification.id,
                       "composite": score.composite, "finalized": True},
        )

    def resume_if_complete(self) -> HandlerResult | None:
        """If an item was fully probed but never finalized (tab closed / crash mid-
        classification), finish it now. Called once per render before the chat input."""
        item = self.get_active_item()
        if item is None:
            return None
        if not self.repo.get_probes(item.id):  # type: ignore[arg-type]
            return None  # probe generation never completed — next message regenerates
        if self._next_unanswered_probe(item.id) is not None:  # type: ignore[arg-type]
            return None  # still answering
        result = self._finalize_item(item, PURCHASE_SESSION)
        self._append_turn(PURCHASE_SESSION, "assistant", result.assistant_message,
                          intent=result.section)
        return result

    def _fire_notification(self, *, kind: str, title: str, body: str,
                           priority: str = "default", tags: list[str] | None = None) -> None:
        """Best-effort push via the injected notifier (no-op if none / no user)."""
        if self.notifier is None or self.user_id is None:
            return
        try:
            self.notifier(self.user_id, kind, title, body, priority, tags or [])
        except Exception:  # noqa: BLE001 - notifications must never break the flow
            logger.warning("notify_failed", extra={"kind": kind})

    # ---- post-classification actions ------------------------------------
    def record_override(self, classification_id: int, new_class: str, reason: str,
                        item_id: int) -> None:
        """User disagrees with the AI class. Log it, re-score using the new class, and
        learn the marker phrase for future classifications."""
        self.repo.add_override(Override(
            classification_id=classification_id, new_class=new_class, reason=reason,
        ))
        # Re-scoring calls the LLM; never let a failure undo the recorded override.
        try:
            self.recompute_priority(item_id)
        except Exception:  # noqa: BLE001 - best-effort; override is already saved
            logger.warning("override_rescore_failed", extra={"item_id": item_id})
        self._record_calibration(classification_id, new_class, reason, item_id)

    def _record_calibration(self, classification_id: int, new_class: str, reason: str,
                            item_id: int) -> None:
        """Extract the marker phrase explaining why the user's class differs from the
        AI's and store it as a talk_pattern (injected as few-shot into future
        classifications). Best-effort — never breaks the override."""
        try:
            original = self.repo.get_classification(classification_id)
            item = self.repo.get_item(item_id)
            if original is None or item is None or original.classification == new_class:
                return
            prompt = self.llm.render_prompt(
                "calibration",
                item=item.name,
                category=item.category or "",
                user_class=new_class,
                user_reason=reason,
                ai_class=original.classification,
                ai_reasoning=original.reasoning or "",
            )
            diff = self.llm.generate(prompt, model="reasoning", response_schema=CalibrationDiff)
            self.repo.add_talk_pattern(TalkPattern(
                user_id=self.user_id,
                marker_phrase=diff.marker_phrase,
                expected_class=new_class,  # type: ignore[arg-type]
                observed_class=diff.ai_class,
                category=item.category,
                note=diff.note,
            ))
        except Exception:  # noqa: BLE001 - calibration is best-effort
            logger.warning("calibration_extract_failed", extra={"item_id": item_id})

    def recompute_priority(self, item_id: int) -> PriorityScore | None:
        """Re-score an item using its effective class (latest override wins)."""
        item = self.repo.get_item(item_id)
        classification = self.repo.get_latest_classification(item_id)
        if item is None or classification is None:
            return None
        overrides = self.repo.get_overrides_for_classification(classification.id)  # type: ignore[arg-type]
        if overrides:
            classification = classification.model_copy(
                update={"classification": overrides[-1].new_class}
            )
        return self._score_item(item, classification)

    def mark_purchased(self, item_id: int) -> None:
        self.repo.update_item_status(item_id, "purchased")

    def drop_item(self, item_id: int) -> None:
        self.repo.update_item_status(item_id, "dropped")
