"""Duplicate policy engine.

Overlapping exports often contain the same event twice. A record is a duplicate
when another record has the same ``transaction_id`` and ``event_date`` (the
``idx_tx_id`` unique index). Every duplicate is counted; the policy decides
what happens to it:

* ``skip``   keeps the row already stored (the default, nothing is overwritten);
* ``update`` overwrites the stored row's account, action, amount and user with
  the newer values, and records the newer file as its provenance.
"""

from __future__ import annotations

import sqlite3
from enum import Enum

from audit_search.errors import AuditSearchError
from audit_search.models import Transaction

# Only touch the row when a business field actually differs, so "updated"
# counts real changes rather than identical re-imports.
UPDATE_SQL = (
    "UPDATE audit_events SET account_id = ?, action_type = ?, amount = ?, user_id = ?, "
    "source_file = ?, file_hash = ?, imported_at = ? "
    "WHERE transaction_id = ? AND event_date = ? "
    "AND NOT (account_id IS ? AND action_type IS ? AND amount IS ? AND user_id IS ?)"
)


class DuplicatePolicy(str, Enum):
    SKIP = "skip"
    UPDATE = "update"

    @classmethod
    def parse(cls, value: str | DuplicatePolicy) -> DuplicatePolicy:
        try:
            return cls(str(value.value if isinstance(value, cls) else value).strip().lower())
        except ValueError:
            raise AuditSearchError(
                f"unknown duplicate policy {value!r}; choose 'skip' or 'update'"
            ) from None


def resolve_duplicate(
    conn: sqlite3.Connection, record: Transaction, policy: DuplicatePolicy
) -> bool:
    """Apply ``policy`` to a record whose key already exists. Return True if a row changed."""
    if policy is DuplicatePolicy.SKIP:
        return False
    cursor = conn.execute(
        UPDATE_SQL,
        (
            record.account_id,
            record.action_type,
            record.amount,
            record.user_id,
            record.source_file,
            record.file_hash,
            record.imported_at,
            record.transaction_id,
            record.event_date,
            record.account_id,
            record.action_type,
            record.amount,
            record.user_id,
        ),
    )
    return cursor.rowcount > 0
