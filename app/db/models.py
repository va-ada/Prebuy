"""Pydantic v2 models mirroring the SQLite schema.

One model per table. `id` and the timestamp columns are optional so callers can
pass partially-constructed instances on insert; the repo fills them in after the
row exists.

JSON-blob columns (details_json, flags_json, payload_json) are typed as `dict | None`
on the Python side; the repo handles JSON (de)serialisation on save/load.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Classification = Literal["need", "want"]
Role = Literal["user", "assistant", "system"]
ItemStatus = Literal["probing", "classified", "purchased", "dropped", "waiting"]
Recommendation = Literal["buy_now", "wait", "skip", "more_info"]
ExpenseSource = Literal["ai_proposed", "user_confirmed", "user_added", "not_applicable"]
NotifyStatus = Literal["sent", "failed", "queued"]


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class User(_Base):
    id: int | None = None
    name: str
    age: int | None = None
    height_cm: int | None = None
    occupation: str | None = None
    institution: str | None = None
    city: str | None = None
    locality: str | None = None
    residence_type: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class Possession(_Base):
    id: int | None = None
    user_id: int
    category: str
    label: str | None = None
    details: dict[str, Any] | None = None  # serialised to/from `details_json` column
    condition: str | None = None
    age_months: int | None = None
    created_at: str | None = None
    updated_at: str | None = None


class ExpenseEstimate(_Base):
    id: int | None = None
    user_id: int
    category: str
    ai_estimate_min: int | None = None
    ai_estimate_max: int | None = None
    ai_rationale: str | None = None
    user_confirmed_value: int | None = None
    user_notes: str | None = None
    currency: str = "INR"
    period: str = "monthly"
    source: ExpenseSource
    created_at: str | None = None


class Item(_Base):
    id: int | None = None
    user_id: int
    name: str
    category: str | None = None
    raw_request: str | None = None
    status: ItemStatus
    dirty: bool = True
    created_at: str | None = None
    updated_at: str | None = None


class Probe(_Base):
    id: int | None = None
    item_id: int
    question: str
    answer: str | None = None
    asked_at: str | None = None


class ClassificationRow(_Base):
    id: int | None = None
    item_id: int
    classification: Classification
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str | None = None
    flags: list[str] | None = None  # serialised to/from `flags_json` column
    recommendation: Recommendation
    model: str | None = None
    created_at: str | None = None


class PriorityScore(_Base):
    id: int | None = None
    item_id: int
    urgency: int = Field(ge=0, le=100)
    roi: int = Field(ge=0, le=100)
    usage_fit: int = Field(ge=0, le=100)
    longevity: int = Field(ge=0, le=100)
    need_weight: int = Field(ge=0, le=100)
    composite: int = Field(ge=0, le=100)
    reasoning: str | None = None
    computed_at: str | None = None


class ConversationTurn(_Base):
    id: int | None = None
    user_id: int
    session_id: str
    role: Role
    content: str
    intent: str | None = None
    turn_index: int
    created_at: str | None = None


class TalkPattern(_Base):
    id: int | None = None
    user_id: int
    marker_phrase: str
    expected_class: Classification | None = None
    observed_class: Classification | None = None
    category: str | None = None
    note: str | None = None
    created_at: str | None = None


class Override(_Base):
    id: int | None = None
    classification_id: int
    new_class: Classification
    reason: str | None = None
    created_at: str | None = None


class Notification(_Base):
    id: int | None = None
    user_id: int
    kind: str
    payload: dict[str, Any] | None = None  # serialised to/from `payload_json` column
    sent_at: str | None = None
    status: NotifyStatus
