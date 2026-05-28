-- prebuy v1 schema — plan.md Phase 2.1
-- All CREATE statements are IF NOT EXISTS so the migration runner can be re-applied
-- on every container start without losing data.

CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    age             INTEGER,
    height_cm       INTEGER,
    occupation      TEXT,
    institution     TEXT,
    city            TEXT,
    locality        TEXT,
    residence_type  TEXT,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS possessions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    category        TEXT NOT NULL,
    label           TEXT,
    details_json    TEXT,
    condition       TEXT,
    age_months      INTEGER,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_possessions_user_category
    ON possessions(user_id, category);

CREATE TABLE IF NOT EXISTS expense_estimates (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id                 INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    category                TEXT NOT NULL,
    ai_estimate_min         INTEGER,
    ai_estimate_max         INTEGER,
    ai_rationale            TEXT,
    user_confirmed_value    INTEGER,
    user_notes              TEXT,
    currency                TEXT NOT NULL DEFAULT 'INR',
    period                  TEXT NOT NULL DEFAULT 'monthly',
    source                  TEXT NOT NULL
                                CHECK (source IN ('ai_proposed', 'user_confirmed', 'user_added', 'not_applicable')),
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_expense_estimates_user
    ON expense_estimates(user_id);

CREATE TABLE IF NOT EXISTS items (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name            TEXT NOT NULL,
    category        TEXT,
    raw_request     TEXT,
    status          TEXT NOT NULL
                        CHECK (status IN ('probing', 'classified', 'purchased', 'dropped', 'waiting')),
    dirty           INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_items_user_status
    ON items(user_id, status);

CREATE TABLE IF NOT EXISTS probes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id     INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    question    TEXT NOT NULL,
    answer      TEXT,
    asked_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_probes_item
    ON probes(item_id);

CREATE TABLE IF NOT EXISTS classifications (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id         INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    classification  TEXT NOT NULL CHECK (classification IN ('need', 'want')),
    confidence      REAL NOT NULL CHECK (confidence BETWEEN 0.0 AND 1.0),
    reasoning       TEXT,
    flags_json      TEXT,
    recommendation  TEXT NOT NULL
                        CHECK (recommendation IN ('buy_now', 'wait', 'skip', 'more_info')),
    model           TEXT,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_classifications_item
    ON classifications(item_id);

CREATE TABLE IF NOT EXISTS priority_scores (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id         INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    urgency         INTEGER NOT NULL CHECK (urgency BETWEEN 0 AND 100),
    roi             INTEGER NOT NULL CHECK (roi BETWEEN 0 AND 100),
    usage_fit       INTEGER NOT NULL CHECK (usage_fit BETWEEN 0 AND 100),
    longevity       INTEGER NOT NULL CHECK (longevity BETWEEN 0 AND 100),
    need_weight     INTEGER NOT NULL CHECK (need_weight BETWEEN 0 AND 100),
    composite       INTEGER NOT NULL CHECK (composite BETWEEN 0 AND 100),
    reasoning       TEXT,
    computed_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_priority_scores_item
    ON priority_scores(item_id, computed_at);

CREATE TABLE IF NOT EXISTS conversations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    session_id  TEXT NOT NULL,
    role        TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
    content     TEXT NOT NULL,
    intent      TEXT,
    turn_index  INTEGER NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_conversations_session
    ON conversations(user_id, session_id, turn_index);

CREATE TABLE IF NOT EXISTS talk_patterns (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    marker_phrase   TEXT NOT NULL,
    expected_class  TEXT,
    observed_class  TEXT,
    category        TEXT,
    note            TEXT,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_talk_patterns_user_cat
    ON talk_patterns(user_id, category);

CREATE TABLE IF NOT EXISTS overrides (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    classification_id   INTEGER NOT NULL REFERENCES classifications(id) ON DELETE CASCADE,
    new_class           TEXT NOT NULL CHECK (new_class IN ('need', 'want')),
    reason              TEXT,
    created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS notifications (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind            TEXT NOT NULL,
    payload_json    TEXT,
    sent_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    status          TEXT NOT NULL CHECK (status IN ('sent', 'failed', 'queued'))
);

CREATE INDEX IF NOT EXISTS idx_notifications_user
    ON notifications(user_id, sent_at);
