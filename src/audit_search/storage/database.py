"""SQLite connection handling and batched, parameterised writes.

All SQL in this package uses ``?`` placeholders; values are never formatted into
SQL text. This module is the only place that knows the storage engine, so moving
to another database would change this module and ``search/queries.py`` only.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from audit_search.errors import StorageError
from audit_search.models import TRANSACTION_FIELDS, ImportSummary, Transaction
from audit_search.storage.duplicates import DuplicatePolicy, resolve_duplicate

SCHEMA_VERSION = 1
_SET_SCHEMA_VERSION = "PRAGMA user_version = 1"  # PRAGMA values cannot be bound with "?"

INSERT_SQL = (
    "INSERT OR IGNORE INTO audit_events (transaction_id, event_date, account_id, action_type, "
    "amount, user_id, source_file, file_hash, imported_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
)
SELECT_COLUMNS = ", ".join(TRANSACTION_FIELDS)


@dataclass
class BatchResult:
    inserted: int = 0
    duplicates: int = 0
    updated: int = 0


def load_schema() -> str:
    return resources.files("audit_search.storage").joinpath("schema.sql").read_text("utf-8")


def connect(path: str | Path) -> sqlite3.Connection:
    """Open (or create) the database at ``path`` and make sure the schema exists.

    ``":memory:"`` gives a throw-away database, which the tests use.
    """
    target = str(path)
    if target != ":memory:":
        parent = Path(target).expanduser().resolve().parent
        if not parent.is_dir():
            raise StorageError(f"folder for database does not exist: {parent}")
    try:
        conn = sqlite3.connect(target)
        conn.row_factory = sqlite3.Row
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            conn.close()
            raise StorageError(
                f"{target} was created by a newer version of audit-search (schema {version})"
            )
        conn.executescript(load_schema())
        conn.execute(_SET_SCHEMA_VERSION)
        conn.commit()
    except sqlite3.DatabaseError as exc:
        raise StorageError(f"cannot open database {target}: {exc}") from None
    return conn


def insert_batch(
    conn: sqlite3.Connection, records: Iterable[Transaction], policy: DuplicatePolicy
) -> BatchResult:
    """Insert ``records`` in one transaction and apply ``policy`` to duplicates."""
    result = BatchResult()
    with conn:
        for record in records:
            cursor = conn.execute(
                INSERT_SQL,
                (
                    record.transaction_id,
                    record.event_date,
                    record.account_id,
                    record.action_type,
                    record.amount,
                    record.user_id,
                    record.source_file,
                    record.file_hash,
                    record.imported_at,
                ),
            )
            if cursor.rowcount == 1:
                result.inserted += 1
            else:
                result.duplicates += 1
                if resolve_duplicate(conn, record, policy):
                    result.updated += 1
    return result


def record_import(conn: sqlite3.Connection, summary: ImportSummary, imported_at: str) -> None:
    with conn:
        conn.execute(
            "INSERT INTO import_runs (source_file, file_hash, imported_at, policy, rows_read, "
            "inserted, duplicates, updated, rejected) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                summary.source_file,
                summary.file_hash,
                imported_at,
                summary.policy,
                summary.read,
                summary.inserted,
                summary.duplicates,
                summary.updated,
                summary.rejected,
            ),
        )


def previous_import(conn: sqlite3.Connection, file_hash: str) -> str | None:
    """Return when a file with this SHA-256 was last imported, if ever."""
    row = conn.execute(
        "SELECT imported_at FROM import_runs WHERE file_hash = ? ORDER BY id DESC LIMIT 1",
        (file_hash,),
    ).fetchone()
    return row["imported_at"] if row else None


def recent_imports(conn: sqlite3.Connection, limit: int = 5) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT source_file, imported_at, policy, rows_read, inserted, duplicates, updated, "
        "rejected FROM import_runs ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()


def row_to_transaction(row: sqlite3.Row) -> Transaction:
    return Transaction(**{name: row[name] for name in TRANSACTION_FIELDS})
