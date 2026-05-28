"""Pydantic v2 schemas the LLM is asked to fill via Gemini's structured output mode.

Each schema doubles as the Pydantic class passed to GenerateContentConfig.response_schema —
the SDK parses Gemini's JSON output straight into instances of these models.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# Re-use the same enum-like aliases as app.db.models so flows can swap between
# storage models and LLM schemas without translation tables.
NeedWant = Literal["need", "want"]
Recommendation = Literal["buy_now", "wait", "skip", "more_info"]
OnboardingSection = Literal["BASIC", "POSSESSIONS", "EXPENSES"]
ProposalConfidence = Literal["low", "medium", "high"]


class _Base(BaseModel):
    # NOTE: do NOT set extra="forbid" here. Pydantic translates extra="forbid"
    # into `additionalProperties: false` in the JSON Schema, which Gemini's
    # response_schema validator rejects with "Unknown name additionalProperties".
    # We rely on Gemini to fill exactly the declared fields; any extras are
    # silently dropped by Pydantic's default behaviour.
    model_config = ConfigDict(populate_by_name=True)


# --- Onboarding ---------------------------------------------------------------
# Per-section schemas. Gemini's response_schema only accepts a constrained subset
# of JSON Schema — open `dict[str, Any]` fields confuse it. We declare each
# section's fields explicitly.

ResidenceType = Literal["hostel", "family", "PG", "rented_flat"]


class BasicProfileExtraction(_Base):
    """LLM response for one turn of BASIC onboarding. Any field the user *did*
    provide in this turn gets a value; missing fields stay None."""
    name: str | None = None
    age: int | None = None
    height_cm: int | None = None
    occupation: str | None = None
    institution: str | None = None
    sem: int | None = None
    city: str | None = None
    locality: str | None = None
    residence_type: ResidenceType | None = None
    next_question: str
    section_complete: bool


class InventoryItem(_Base):
    """LLM-facing model for a possession. `notes` is a free-form string holding
    any extra specifics (plan/storage/use case/etc.). The orchestrator wraps it
    into the DB's `details_json` blob as {"notes": "..."} so the storage layer
    remains structured-ready for v3+.

    `dict[str, Any]` is intentionally avoided here — it emits
    `additionalProperties` in the JSON Schema and Gemini rejects that.
    """
    category: str
    label: str | None = None
    notes: str | None = None
    condition: str | None = None
    age_months: int | None = None


class InventorySnapshot(_Base):
    possessions: list[InventoryItem]
    gaps_identified: list[str] = Field(default_factory=list)


class PossessionsTurn(_Base):
    """LLM response for one turn of POSSESSIONS onboarding. May extract zero or
    more possessions from the current user message; `next_category_question`
    is what to ask about next (or a `section_complete=true` signal when done)."""
    new_possessions: list[InventoryItem] = Field(default_factory=list)
    next_category_question: str
    section_complete: bool


class ExpenseProposal(_Base):
    category: str
    min_inr: int = Field(ge=0)
    max_inr: int = Field(ge=0)
    rationale: str
    confidence: ProposalConfidence


class ExpenseProposalBatch(_Base):
    items: list[ExpenseProposal]


# --- Intake / probing ---------------------------------------------------------
class IntentExtraction(_Base):
    intent: Literal["purchase_request", "other"]
    item: str | None = None
    raw: str


class ProbeQuestions(_Base):
    questions: list[str] = Field(min_length=3, max_length=5)
    category: str
    reasoning: str


# --- Classification -----------------------------------------------------------
class ClassificationResponse(_Base):
    """The classifier's output. `class_` is the Pydantic field name; the JSON key
    is "class" via the alias, since "class" is a reserved word in Python."""
    class_: NeedWant = Field(alias="class")
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str
    flags: list[str] = Field(default_factory=list)
    recommendation: Recommendation


# --- Priority scoring ---------------------------------------------------------
class PriorityScoresResponse(_Base):
    urgency: int = Field(ge=0, le=100)
    roi: int = Field(ge=0, le=100)
    usage_fit: int = Field(ge=0, le=100)
    longevity: int = Field(ge=0, le=100)
    reasoning: str


# --- Calibration --------------------------------------------------------------
class CalibrationDiff(_Base):
    ai_class: NeedWant
    marker_phrase: str
    note: str
