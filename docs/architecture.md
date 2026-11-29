# Architecture

The tool is a layered Python package. Each layer lives in its own folder and
only talks to the layer next to it, so each part can be tested and replaced on
its own.

```mermaid
flowchart TD
    U[User: CLI, menu or localhost dashboard] -->|import| R[ingest/: stream CSV or JSON rows]
    U -->|find / range / export| C[search/: validate criteria]
    R --> V[ingest/validator.py: required keys]
    V --> N[normalize/: ISO 8601 UTC dates, numeric amounts]
    N --> S[storage/: 1,000-row batches + duplicate policy]
    S --> DB[(SQLite: audit_events)]
    C -->|dates normalised the same way| Q[search/queries.py: parameterised SQL]
    Q -->|indexed lookup| DB
    DB --> O[export/: terminal table or CSV file]
    S --> SUM[Import summary: accepted, rejected, duplicates]
```

## Layers

| Layer | Module | Input → output |
|---|---|---|
| Entry points | `cli.py`, `menu.py`, `web/app.py`, `__main__.py` | user commands → service calls, printed results |
| Service | `importer.py` | file path → `ImportSummary` (wires the import layers together) |
| Ingest | `ingest/csv_parser.py`, `ingest/json_parser.py` | file → stream of `RawRecord` or `Rejection` |
| Validate | `ingest/validator.py` | `RawRecord` → canonical field dict, or `Rejection` |
| Normalise | `normalize/dates.py`, `normalize/fields.py` | canonical fields → `Transaction` |
| Storage | `storage/database.py`, `storage/duplicates.py`, `storage/schema.sql` | batches of `Transaction` → rows, counts |
| Search | `search/queries.py` | `SearchCriteria` → ordered `list[Transaction]` |
| Output | `export/formatter.py`, `export/csv_writer.py` | `Transaction`s → text table / CSV file |
| Shared | `models.py`, `errors.py`, `config.py` | dataclasses, exception types, defaults |

`Transaction` (in `models.py`) is the one record type every layer agrees on.
Every expected failure is an `AuditSearchError` subclass; the CLI, menu and
dashboard show its message instead of a traceback.

## Import path

1. `importer.import_file` checks that the file exists, hashes it (SHA-256) and
   notes if the same file was imported before.
2. The parser streams records. CSV is read row by row with the `csv` module.
   JSON arrays and JSON Lines are read element by element with
   `json.JSONDecoder.raw_decode` over 64 KiB chunks, so memory stays flat on
   large files.
3. The validator maps source column names to canonical fields (`Transaction ID`,
   `transactionId` and `txn_id` all become `transaction_id`) and rejects rows
   without a transaction ID or date.
4. The normaliser converts the date to ISO 8601 UTC, casts the amount to a
   float, trims text and upper-cases the action type. A bad date or amount
   rejects the row with its reason.
5. Valid records are written in batches of 1,000, one SQLite transaction per
   batch, with `INSERT OR IGNORE`. A record that is ignored is a duplicate;
   the duplicate policy decides what happens next.
6. The import is recorded in `import_runs`, and the summary is returned.

Malformed input never crashes an import:

* a CSV row with the wrong number of columns is rejected rather than padded or
  truncated, because guessing would shift values into the wrong columns;
* empty cells are fine and become `NULL`;
* a JSON array element that is not an object is rejected; if the JSON becomes
  unreadable mid-file, everything before that point is kept and the rest is
  reported as skipped;
* a file that is not UTF-8 stops with a clear message. Batches already committed
  stay, and re-running the import with `skip` completes it safely.

## Search path

1. Raw input goes through `build_criteria`, which uses the same date normaliser
   as the import and rejects bad input (start after end, empty prefix, a
   non-numeric amount).
2. `build_query` assembles SQL from a fixed table of `WHERE` fragments. Values
   are only ever passed as `?` parameters.
3. Results are ordered by `event_date, transaction_id, id`.

| Search | SQL | Index |
|---|---|---|
| Exact ID | `transaction_id = ?` | `idx_tx_id` |
| ID prefix | `transaction_id >= ? AND transaction_id < ?` | `idx_tx_id` |
| Date range | `event_date BETWEEN ? AND ?` | `idx_tx_date` |
| User / action filter | `user_id = ?` / `action_type = ?` | `idx_user` / `idx_action` |

The prefix lookup is a range, not `LIKE 'TX-98%'`: SQLite's `LIKE` is
case-insensitive, so it cannot use a normal index. It would also treat `%` and
`_` in IDs as wildcards. The range form is index-friendly and treats every
character literally. `tests/unit/test_queries.py` checks with
`EXPLAIN QUERY PLAN` that the indexes are used.

## Data model

```sql
CREATE TABLE audit_events (
    id             INTEGER PRIMARY KEY,
    transaction_id TEXT NOT NULL,
    event_date     TEXT NOT NULL,   -- ISO 8601 UTC
    account_id     TEXT,
    action_type    TEXT,
    amount         REAL,
    user_id        TEXT,
    source_file    TEXT,            -- provenance
    file_hash      TEXT,            -- provenance (SHA-256 of the source file)
    imported_at    TEXT             -- provenance (ISO 8601 UTC)
);
CREATE UNIQUE INDEX idx_tx_id   ON audit_events(transaction_id, event_date);
CREATE INDEX        idx_tx_date ON audit_events(event_date);
CREATE INDEX        idx_user    ON audit_events(user_id);
CREATE INDEX        idx_action  ON audit_events(action_type);
```

Because dates are stored as ISO 8601 UTC text, alphabetical order equals
chronological order, so `idx_tx_date` serves range queries directly.

`import_runs` keeps one row per import (file, hash, time, policy and counts).
`audit-search stats` shows it.

## Duplicate rules

A record is a **duplicate** when another record has the same
`transaction_id` **and** `event_date`. In other words, it is the same event of
the same transaction. One transaction can still have several events at
different times (for example a disbursement and a later reversal). All of them
are kept, and `find --id` lists them in date order.

Every duplicate is counted in the import summary. The policy decides what
happens to it:

| Policy | Effect |
|---|---|
| `skip` (default) | The stored row is kept unchanged. Re-importing a file is harmless. |
| `update` | The stored row's account, action, amount and user are replaced with the new values, and its provenance points to the new file. `updated` counts only rows whose values actually changed. Within one file, the last occurrence wins. |

## Deviations from the design document

| Design document | Implementation | Why |
|---|---|---|
| `idx_tx_id ON (transaction_id)` | `UNIQUE idx_tx_id ON (transaction_id, event_date)` | `INSERT OR IGNORE` needs a unique key to detect duplicates. With both indexes, SQLite always picked the composite one, because it also returns rows already sorted by date. A single-column index would cost write time and never be used. The name is kept. |
| No service module | `importer.py` | Keeps the CLI, menu and dashboard thin: all three call the same import function. |
| — | `errors.py` | One exception hierarchy, so every entry point reports errors the same way. |
| Provenance as a stretch goal | `source_file`, `file_hash`, `imported_at` columns + `import_runs` table | Cheap to add from the start and avoids a schema migration later. |

## Extending

* **New filter:** add a fragment to `_CLAUSES` and a field to `SearchCriteria`
  in `search/queries.py`, then add an index in `schema.sql` if needed.
* **New input format** (XML, Excel): add a parser in `ingest/` that yields
  `RawRecord`/`Rejection`, then register its extension in `ingest/__init__.py`.
* **Another database** (PostgreSQL for many users): replace
  `storage/database.py` and the SQL in `search/queries.py`. Nothing else touches
  SQLite.
