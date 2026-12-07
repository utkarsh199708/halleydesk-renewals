-- X-10 (RR-155): outcome events for the Halley Desk collector. The number is the ticket's, so it
-- cannot meet a migration another branch adds. The same SQL is in app/hd_events/outbox.py (SCHEMA),
-- which creates the tables the first time an event is written; a test keeps the two the same.
-- Both tables stay empty while HD_EVENTS is off. Written in the SQLite dialect; times are ISO text
-- in India time, as in every other table.
--
-- hd_events_outbox.status:  pending    waiting for next_attempt_at
--                           delivered  the collector accepted it (or already had it)
--                           failed     refused for good, or given up 7 days after the first attempt
-- body is the event exactly as it is sent: hashed keys only, no personal data.

CREATE TABLE IF NOT EXISTS hd_events_outbox (
    id               INTEGER PRIMARY KEY,
    event_id         TEXT    NOT NULL UNIQUE,
    event_name       TEXT    NOT NULL,
    tenant_id        TEXT    NOT NULL,
    occurred_at      TEXT    NOT NULL,
    body             TEXT    NOT NULL,
    status           TEXT    NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'delivered', 'failed')),
    attempts         INTEGER NOT NULL DEFAULT 0,
    next_attempt_at  TEXT    NOT NULL,
    first_attempt_at TEXT,
    last_code        INTEGER,
    last_result      TEXT,
    created_at       TEXT    NOT NULL,
    finished_at      TEXT
);

CREATE INDEX IF NOT EXISTS idx_hd_events_due ON hd_events_outbox (status, next_attempt_at, id);

CREATE TABLE IF NOT EXISTS hd_renewal_facts (
    renewal_ref      TEXT PRIMARY KEY,
    assigned_group   TEXT CHECK (assigned_group IS NULL OR assigned_group IN ('ria', 'holdout')),
    rule_version     TEXT,
    assigned_at      TEXT,
    completed_by     TEXT CHECK (completed_by IS NULL OR completed_by IN ('whatsapp', 'voice', 'customer_process')),
    completed_at     TEXT
);
