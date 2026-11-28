-- RR-21: the durable outbox. Reminders and v2.0 write-backs can be written here and sent by a worker
-- (app/runtime.py): at least once, one row per idempotency key, retried with backoff, leased so that two
-- workers never send the same row. Written in the SQLite dialect; app/storage/dialect.py rewrites it for
-- PostgreSQL. Times are ISO text in India time, as in every other table.
--
-- status:  pending   waiting for available_at
--          sending   claimed by locked_by until locked_until (a lease; an expired one is taken over)
--          delivered done; result holds what the handler returned
--          dead      refused, or out of attempts; last_error says why. Never picked up again.

CREATE TABLE IF NOT EXISTS outbox (
    id              INTEGER PRIMARY KEY,
    topic           TEXT    NOT NULL CHECK (topic IN ('reminder', 'v2_status', 'v2_renewed_policy')),
    idempotency_key TEXT    NOT NULL UNIQUE,
    payload         TEXT    NOT NULL,
    status          TEXT    NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'sending', 'delivered', 'dead')),
    attempts        INTEGER NOT NULL DEFAULT 0,
    max_attempts    INTEGER NOT NULL DEFAULT 8 CHECK (max_attempts > 0),
    available_at    TEXT    NOT NULL,
    locked_by       TEXT,
    locked_until    TEXT,
    last_error      TEXT,
    result          TEXT,
    created_at      TEXT    NOT NULL,
    delivered_at    TEXT
);

CREATE INDEX IF NOT EXISTS idx_outbox_due ON outbox (status, available_at, id);
