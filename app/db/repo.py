"""Repo — CRUD for every table + a small set of convenience queries.

The repo owns the SQLite connection. Single instance per process is fine for v1
(single-user, WAL mode). Streamlit reruns share the same Repo via st.cache_resource
when wired up in Phase 9.

JSON columns (details_json, flags_json, payload_json) are (de)serialised here so
callers always see Python dicts / lists.
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from typing import Any

from app.db import get_connection, init_db
from app.db.models import (
    ClassificationRow,
    ConversationTurn,
    ExpenseEstimate,
    Item,
    Notification,
    Override,
    Possession,
    PriorityScore,
    Probe,
    TalkPattern,
    User,
)


def _dumps(value: Any) -> str | None:
    return None if value is None else json.dumps(value, ensure_ascii=False)


def _loads(value: str | None) -> Any:
    return None if value is None else json.loads(value)


class Repo:
    def __init__(self, db_path: str):
        self.db_path = db_path
        init_db(db_path)
        self._conn = get_connection(db_path)

    @property
    def conn(self) -> sqlite3.Connection:
        return self._conn

    def close(self) -> None:
        self._conn.close()

    # ------------------------------------------------------------------ users --
    def create_user(self, user: User) -> User:
        cur = self._conn.execute(
            """
            INSERT INTO users (name, age, height_cm, occupation, institution, city,
                               locality, residence_type)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (user.name, user.age, user.height_cm, user.occupation, user.institution,
             user.city, user.locality, user.residence_type),
        )
        return self.get_user(cur.lastrowid)  # type: ignore[arg-type]

    def get_user(self, user_id: int) -> User | None:
        row = self._conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return User(**dict(row)) if row else None

    def list_users(self) -> list[User]:
        rows = self._conn.execute("SELECT * FROM users ORDER BY id").fetchall()
        return [User(**dict(r)) for r in rows]

    def update_user(self, user: User) -> User:
        assert user.id is not None, "update_user requires user.id"
        self._conn.execute(
            """
            UPDATE users
            SET name = ?, age = ?, height_cm = ?, occupation = ?, institution = ?,
                city = ?, locality = ?, residence_type = ?,
                updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            WHERE id = ?
            """,
            (user.name, user.age, user.height_cm, user.occupation, user.institution,
             user.city, user.locality, user.residence_type, user.id),
        )
        return self.get_user(user.id)  # type: ignore[return-value]

    # ------------------------------------------------------------ possessions --
    def add_possession(self, p: Possession) -> Possession:
        cur = self._conn.execute(
            """
            INSERT INTO possessions (user_id, category, label, details_json, condition, age_months)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (p.user_id, p.category, p.label, _dumps(p.details), p.condition, p.age_months),
        )
        return self.get_possession(cur.lastrowid)  # type: ignore[arg-type]

    def get_possession(self, pid: int) -> Possession | None:
        row = self._conn.execute("SELECT * FROM possessions WHERE id = ?", (pid,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["details"] = _loads(d.pop("details_json"))
        return Possession(**d)

    def get_possessions(self, user_id: int, category: str | None = None) -> list[Possession]:
        if category is None:
            rows = self._conn.execute(
                "SELECT * FROM possessions WHERE user_id = ? ORDER BY category, id",
                (user_id,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM possessions WHERE user_id = ? AND category = ? ORDER BY id",
                (user_id, category),
            ).fetchall()
        out = []
        for row in rows:
            d = dict(row)
            d["details"] = _loads(d.pop("details_json"))
            out.append(Possession(**d))
        return out

    # ----------------------------------------------------- expense_estimates --
    def add_expense_estimate(self, e: ExpenseEstimate) -> ExpenseEstimate:
        cur = self._conn.execute(
            """
            INSERT INTO expense_estimates (user_id, category, ai_estimate_min, ai_estimate_max,
                                           ai_rationale, user_confirmed_value, user_notes,
                                           currency, period, source)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (e.user_id, e.category, e.ai_estimate_min, e.ai_estimate_max, e.ai_rationale,
             e.user_confirmed_value, e.user_notes, e.currency, e.period, e.source),
        )
        row = self._conn.execute(
            "SELECT * FROM expense_estimates WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
        return ExpenseEstimate(**dict(row))

    def get_expense_estimates(self, user_id: int) -> list[ExpenseEstimate]:
        rows = self._conn.execute(
            "SELECT * FROM expense_estimates WHERE user_id = ? ORDER BY category, id",
            (user_id,),
        ).fetchall()
        return [ExpenseEstimate(**dict(r)) for r in rows]

    # ------------------------------------------------------------------ items --
    def add_item(self, it: Item) -> Item:
        cur = self._conn.execute(
            """
            INSERT INTO items (user_id, name, category, raw_request, status, dirty)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (it.user_id, it.name, it.category, it.raw_request, it.status, int(it.dirty)),
        )
        return self.get_item(cur.lastrowid)  # type: ignore[arg-type]

    def get_item(self, item_id: int) -> Item | None:
        row = self._conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["dirty"] = bool(d["dirty"])
        return Item(**d)

    def update_item_status(self, item_id: int, status: str) -> Item:
        self._conn.execute(
            """
            UPDATE items
            SET status = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            WHERE id = ?
            """,
            (status, item_id),
        )
        return self.get_item(item_id)  # type: ignore[return-value]

    def mark_item_clean(self, item_id: int) -> None:
        self._conn.execute("UPDATE items SET dirty = 0 WHERE id = ?", (item_id,))

    def mark_item_dirty(self, item_id: int) -> None:
        self._conn.execute("UPDATE items SET dirty = 1 WHERE id = ?", (item_id,))

    # ----------------------------------------------------------------- probes --
    def add_probe(self, p: Probe) -> Probe:
        cur = self._conn.execute(
            "INSERT INTO probes (item_id, question, answer) VALUES (?, ?, ?)",
            (p.item_id, p.question, p.answer),
        )
        row = self._conn.execute("SELECT * FROM probes WHERE id = ?", (cur.lastrowid,)).fetchone()
        return Probe(**dict(row))

    def update_probe_answer(self, probe_id: int, answer: str) -> Probe:
        self._conn.execute("UPDATE probes SET answer = ? WHERE id = ?", (answer, probe_id))
        row = self._conn.execute("SELECT * FROM probes WHERE id = ?", (probe_id,)).fetchone()
        return Probe(**dict(row))

    def get_probes(self, item_id: int) -> list[Probe]:
        rows = self._conn.execute(
            "SELECT * FROM probes WHERE item_id = ? ORDER BY id", (item_id,)
        ).fetchall()
        return [Probe(**dict(r)) for r in rows]

    # -------------------------------------------------------- classifications --
    def add_classification(self, c: ClassificationRow) -> ClassificationRow:
        cur = self._conn.execute(
            """
            INSERT INTO classifications (item_id, classification, confidence, reasoning,
                                         flags_json, recommendation, model)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (c.item_id, c.classification, c.confidence, c.reasoning, _dumps(c.flags),
             c.recommendation, c.model),
        )
        return self.get_classification(cur.lastrowid)  # type: ignore[arg-type]

    def get_classification(self, cid: int) -> ClassificationRow | None:
        row = self._conn.execute(
            "SELECT * FROM classifications WHERE id = ?", (cid,)
        ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["flags"] = _loads(d.pop("flags_json"))
        return ClassificationRow(**d)

    def get_latest_classification(self, item_id: int) -> ClassificationRow | None:
        row = self._conn.execute(
            """
            SELECT * FROM classifications WHERE item_id = ?
            ORDER BY id DESC LIMIT 1
            """,
            (item_id,),
        ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["flags"] = _loads(d.pop("flags_json"))
        return ClassificationRow(**d)

    # -------------------------------------------------------- priority_scores --
    def add_priority_score(self, s: PriorityScore) -> PriorityScore:
        cur = self._conn.execute(
            """
            INSERT INTO priority_scores (item_id, urgency, roi, usage_fit, longevity,
                                         need_weight, composite, reasoning)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (s.item_id, s.urgency, s.roi, s.usage_fit, s.longevity, s.need_weight,
             s.composite, s.reasoning),
        )
        row = self._conn.execute(
            "SELECT * FROM priority_scores WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
        return PriorityScore(**dict(row))

    def get_latest_priority_score(self, item_id: int) -> PriorityScore | None:
        row = self._conn.execute(
            """
            SELECT * FROM priority_scores WHERE item_id = ?
            ORDER BY id DESC LIMIT 1
            """,
            (item_id,),
        ).fetchone()
        return PriorityScore(**dict(row)) if row else None

    # ---------------------------------------------------------- conversations --
    def add_conversation_turn(self, t: ConversationTurn) -> ConversationTurn:
        cur = self._conn.execute(
            """
            INSERT INTO conversations (user_id, session_id, role, content, intent, turn_index)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (t.user_id, t.session_id, t.role, t.content, t.intent, t.turn_index),
        )
        row = self._conn.execute(
            "SELECT * FROM conversations WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
        return ConversationTurn(**dict(row))

    def get_conversation(self, user_id: int, session_id: str) -> list[ConversationTurn]:
        rows = self._conn.execute(
            """
            SELECT * FROM conversations
            WHERE user_id = ? AND session_id = ?
            ORDER BY turn_index
            """,
            (user_id, session_id),
        ).fetchall()
        return [ConversationTurn(**dict(r)) for r in rows]

    # --------------------------------------------------------- talk_patterns --
    def add_talk_pattern(self, p: TalkPattern) -> TalkPattern:
        cur = self._conn.execute(
            """
            INSERT INTO talk_patterns (user_id, marker_phrase, expected_class, observed_class,
                                       category, note)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (p.user_id, p.marker_phrase, p.expected_class, p.observed_class, p.category, p.note),
        )
        row = self._conn.execute(
            "SELECT * FROM talk_patterns WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
        return TalkPattern(**dict(row))

    def get_talk_patterns(self, user_id: int, category: str | None = None) -> list[TalkPattern]:
        if category is None:
            rows = self._conn.execute(
                "SELECT * FROM talk_patterns WHERE user_id = ? ORDER BY id",
                (user_id,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM talk_patterns WHERE user_id = ? AND category = ? ORDER BY id",
                (user_id, category),
            ).fetchall()
        return [TalkPattern(**dict(r)) for r in rows]

    # -------------------------------------------------------------- overrides --
    def add_override(self, o: Override) -> Override:
        cur = self._conn.execute(
            "INSERT INTO overrides (classification_id, new_class, reason) VALUES (?, ?, ?)",
            (o.classification_id, o.new_class, o.reason),
        )
        row = self._conn.execute(
            "SELECT * FROM overrides WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
        return Override(**dict(row))

    def get_overrides_for_classification(self, classification_id: int) -> list[Override]:
        rows = self._conn.execute(
            "SELECT * FROM overrides WHERE classification_id = ? ORDER BY id",
            (classification_id,),
        ).fetchall()
        return [Override(**dict(r)) for r in rows]

    # ---------------------------------------------------------- notifications --
    def add_notification(self, n: Notification) -> Notification:
        cur = self._conn.execute(
            """
            INSERT INTO notifications (user_id, kind, payload_json, status)
            VALUES (?, ?, ?, ?)
            """,
            (n.user_id, n.kind, _dumps(n.payload), n.status),
        )
        row = self._conn.execute(
            "SELECT * FROM notifications WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
        d = dict(row)
        d["payload"] = _loads(d.pop("payload_json"))
        return Notification(**d)

    def get_notifications(self, user_id: int, limit: int = 20) -> list[Notification]:
        rows = self._conn.execute(
            "SELECT * FROM notifications WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["payload"] = _loads(d.pop("payload_json"))
            out.append(Notification(**d))
        return out

    # ----------------------------------------------------- convenience queries --
    def get_full_profile(self, user_id: int) -> dict[str, Any]:
        """Compose the user profile from across tables. Used by classifier + ranker
        as the snapshot they reason over."""
        user = self.get_user(user_id)
        if not user:
            return {}
        return {
            "user": user.model_dump(exclude_none=True),
            "possessions": [p.model_dump(exclude_none=True) for p in self.get_possessions(user_id)],
            "expenses": [
                e.model_dump(exclude_none=True) for e in self.get_expense_estimates(user_id)
            ],
        }

    def get_pending_items_sorted(self, user_id: int) -> list[dict[str, Any]]:
        """Items in {classified, probing, waiting} with their latest priority score
        (if computed) and latest classification, sorted by composite desc."""
        rows = self._conn.execute(
            """
            SELECT i.*,
                   c.classification AS class_,
                   c.confidence     AS confidence,
                   c.recommendation AS recommendation,
                   p.urgency, p.roi, p.usage_fit, p.longevity, p.need_weight, p.composite
            FROM items i
            LEFT JOIN (
                SELECT c1.* FROM classifications c1
                INNER JOIN (
                    SELECT item_id, MAX(id) AS max_id
                    FROM classifications GROUP BY item_id
                ) c2 ON c1.id = c2.max_id
            ) c ON c.item_id = i.id
            LEFT JOIN (
                SELECT p1.* FROM priority_scores p1
                INNER JOIN (
                    SELECT item_id, MAX(id) AS max_id
                    FROM priority_scores GROUP BY item_id
                ) p2 ON p1.id = p2.max_id
            ) p ON p.item_id = i.id
            WHERE i.user_id = ? AND i.status IN ('probing', 'classified', 'waiting')
            ORDER BY COALESCE(p.composite, -1) DESC, i.id ASC
            """,
            (user_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_inventory_for_category(self, user_id: int, category: str) -> list[Possession]:
        return self.get_possessions(user_id, category)

    # ------------------------------------------------------------- low-level --
    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        """Escape hatch for ad-hoc queries (debug page, scripts). Not used by flows."""
        return self._conn.execute(sql, tuple(params))
