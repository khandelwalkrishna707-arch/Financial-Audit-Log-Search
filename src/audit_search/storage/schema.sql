-- Financial Audit Log Search: SQLite schema (version 1).
-- event_date is ISO 8601 UTC text (e.g. 2026-03-14T09:30:00Z), so text order is
-- chronological order and idx_tx_date serves date-range queries directly.

CREATE TABLE IF NOT EXISTS audit_events (
    id             INTEGER PRIMARY KEY,
    transaction_id TEXT NOT NULL,
    event_date     TEXT NOT NULL,   -- ISO 8601 UTC
    account_id     TEXT,
    action_type    TEXT,            -- e.g. DEPOSIT, WITHDRAWAL, DISBURSEMENT
    amount         REAL,
    user_id        TEXT,
    source_file    TEXT,            -- provenance: file the row came from
    file_hash      TEXT,            -- provenance: SHA-256 of that file
    imported_at    TEXT             -- provenance: ISO 8601 UTC import time
);

-- idx_tx_id serves exact and prefix ID lookups (transaction_id is its first
-- column) and is also the duplicate key: the same transaction at the same moment
-- is one event. Its second column lets SQLite return an ID's events already
-- sorted by date. A separate single-column index would never be chosen.
CREATE UNIQUE INDEX IF NOT EXISTS idx_tx_id ON audit_events(transaction_id, event_date);
CREATE INDEX IF NOT EXISTS idx_tx_date ON audit_events(event_date);

-- Indexes for the optional user and action filters.
CREATE INDEX IF NOT EXISTS idx_user   ON audit_events(user_id);
CREATE INDEX IF NOT EXISTS idx_action ON audit_events(action_type);

-- One row per import, so reviewers can see where the data came from.
CREATE TABLE IF NOT EXISTS import_runs (
    id          INTEGER PRIMARY KEY,
    source_file TEXT NOT NULL,
    file_hash   TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    policy      TEXT NOT NULL,
    rows_read   INTEGER NOT NULL,
    inserted    INTEGER NOT NULL,
    duplicates  INTEGER NOT NULL,
    updated     INTEGER NOT NULL,
    rejected    INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_import_hash ON import_runs(file_hash);
