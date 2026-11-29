"""Transaction ID and date-range queries.

Every query is built from fixed SQL fragments joined with ``AND``; user input is
only ever passed as ``?`` parameters. Results are always ordered by
``event_date, transaction_id`` (then row id) so the same search gives the same
order every time.

* Exact ID lookup:  ``transaction_id = ?``                         (uses idx_tx_id)
* Prefix lookup:    ``transaction_id >= ? AND transaction_id < ?`` (uses idx_tx_id)
* Date range:       ``event_date BETWEEN ? AND ?``                 (uses idx_tx_date)

The prefix lookup is written as a range rather than ``LIKE 'abc%'`` because
SQLite's ``LIKE`` is case-insensitive and therefore cannot use the index.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, replace
from datetime import tzinfo
from typing import Any

from audit_search.errors import NormalizationError, QueryError
from audit_search.models import Transaction
from audit_search.normalize.dates import UTC, normalize_bound
from audit_search.normalize.fields import normalize_action, parse_amount
from audit_search.storage.database import SELECT_COLUMNS, row_to_transaction

_BASE_SQL = "SELECT " + SELECT_COLUMNS + " FROM audit_events"
_ORDER_SQL = " ORDER BY event_date, transaction_id, id"

# The only WHERE fragments a query can contain. Values are always bound with "?".
_CLAUSES = {
    "id_exact": "transaction_id = ?",
    "id_prefix": "transaction_id >= ? AND transaction_id < ?",
    "start": "event_date >= ?",
    "end": "event_date <= ?",
    "range": "event_date BETWEEN ? AND ?",
    "account_id": "account_id = ?",
    "user_id": "user_id = ?",
    "action_type": "action_type = ?",
    "min_amount": "amount >= ?",
    "max_amount": "amount <= ?",
}


@dataclass(frozen=True)
class SearchCriteria:
    """What to look for. Dates must already be normalised ISO 8601 UTC strings.

    Build one from raw user input with :func:`build_criteria`.
    """

    transaction_id: str | None = None
    prefix: bool = False
    start: str | None = None
    end: str | None = None
    account_id: str | None = None
    user_id: str | None = None
    action_type: str | None = None
    min_amount: float | None = None
    max_amount: float | None = None
    limit: int | None = None

    def is_empty(self) -> bool:
        return self == SearchCriteria(limit=self.limit)


def build_criteria(
    *,
    transaction_id: str | None = None,
    prefix: bool = False,
    date_from: Any = None,
    date_to: Any = None,
    account_id: str | None = None,
    user_id: str | None = None,
    action_type: str | None = None,
    min_amount: Any = None,
    max_amount: Any = None,
    limit: Any = None,
    assume_tz: tzinfo = UTC,
) -> SearchCriteria:
    """Validate raw input (from the CLI, menu or web form) and normalise it.

    Dates go through the same normaliser used at import, so they match stored values.
    """
    def text(value: Any) -> str | None:
        value = None if value is None else str(value).strip()
        return value or None

    tx = text(transaction_id)
    if prefix and tx is None:
        raise QueryError("a transaction ID prefix must not be empty")
    try:
        start = end = None
        if text(date_from):
            start = normalize_bound(date_from, end=False, assume_tz=assume_tz)
        if text(date_to):
            end = normalize_bound(date_to, end=True, assume_tz=assume_tz)
    except NormalizationError as exc:
        raise QueryError(f"invalid date: {exc}") from None
    if start and end and start > end:
        raise QueryError(f"start date {start} is after end date {end}")
    try:
        low = parse_amount(min_amount) if text(min_amount) else None
        high = parse_amount(max_amount) if text(max_amount) else None
    except NormalizationError as exc:
        raise QueryError(str(exc)) from None
    if low is not None and high is not None and low > high:
        raise QueryError(f"minimum amount {low} is greater than maximum amount {high}")
    row_limit = None
    if text(limit):
        try:
            row_limit = int(str(limit).strip())
        except ValueError:
            raise QueryError(f"limit must be a whole number, got {limit!r}") from None
        if row_limit < 1:
            raise QueryError("limit must be at least 1")
    return SearchCriteria(
        transaction_id=tx,
        prefix=prefix,
        start=start,
        end=end,
        account_id=text(account_id),
        user_id=text(user_id),
        action_type=normalize_action(action_type),
        min_amount=low,
        max_amount=high,
        limit=row_limit,
    )


def build_query(criteria: SearchCriteria) -> tuple[str, list[Any]]:
    """Return the parameterised SQL and its parameters for ``criteria``."""
    clauses: list[str] = []
    params: list[Any] = []

    if criteria.transaction_id is not None:
        if criteria.prefix:
            clauses.append(_CLAUSES["id_prefix"])
            params.extend(_prefix_bounds(criteria.transaction_id))
        else:
            clauses.append(_CLAUSES["id_exact"])
            params.append(criteria.transaction_id)

    if criteria.start is not None and criteria.end is not None:
        clauses.append(_CLAUSES["range"])
        params.extend([criteria.start, criteria.end])
    elif criteria.start is not None:
        clauses.append(_CLAUSES["start"])
        params.append(criteria.start)
    elif criteria.end is not None:
        clauses.append(_CLAUSES["end"])
        params.append(criteria.end)

    for name in ("account_id", "user_id", "action_type", "min_amount", "max_amount"):
        value = getattr(criteria, name)
        if value is not None:
            clauses.append(_CLAUSES[name])
            params.append(value)

    sql = _BASE_SQL
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += _ORDER_SQL
    if criteria.limit is not None:
        sql += " LIMIT ?"
        params.append(criteria.limit)
    return sql, params


def search(conn: sqlite3.Connection, criteria: SearchCriteria) -> list[Transaction]:
    """Run a search and return matching records in stable chronological order."""
    sql, params = build_query(criteria)
    return [row_to_transaction(row) for row in conn.execute(sql, params)]


def find_by_id(
    conn: sqlite3.Connection, transaction_id: str, *, prefix: bool = False
) -> list[Transaction]:
    """Exact (default) or prefix lookup by transaction ID. IDs are case-sensitive."""
    return search(conn, build_criteria(transaction_id=transaction_id, prefix=prefix))


def find_in_range(
    conn: sqlite3.Connection, date_from: Any, date_to: Any, **filters: Any
) -> list[Transaction]:
    """Inclusive date-range search; ``filters`` are any other :func:`build_criteria` options."""
    if date_from in (None, "") or date_to in (None, ""):
        raise QueryError("a date range needs both a start and an end date")
    return search(conn, build_criteria(date_from=date_from, date_to=date_to, **filters))


def query_plan(conn: sqlite3.Connection, criteria: SearchCriteria) -> str:
    """Return SQLite's EXPLAIN QUERY PLAN text, used to prove indexes are used."""
    sql, params = build_query(criteria)
    rows = conn.execute("EXPLAIN QUERY PLAN " + sql, params).fetchall()
    return "\n".join(row["detail"] for row in rows)


def stats(conn: sqlite3.Connection) -> dict[str, Any]:
    """Totals for the ``stats`` command and the dashboard header."""
    totals = conn.execute(
        "SELECT COUNT(*) AS records, COUNT(DISTINCT transaction_id) AS transactions, "
        "MIN(event_date) AS earliest, MAX(event_date) AS latest, "
        "COUNT(DISTINCT source_file) AS files FROM audit_events"
    ).fetchone()
    actions = conn.execute(
        "SELECT COALESCE(action_type, '(none)') AS action, COUNT(*) AS n FROM audit_events "
        "GROUP BY action_type ORDER BY n DESC, action"
    ).fetchall()
    return {
        "records": totals["records"],
        "transactions": totals["transactions"],
        "earliest": totals["earliest"],
        "latest": totals["latest"],
        "files": totals["files"],
        "actions": {row["action"]: row["n"] for row in actions},
    }


def with_limit(criteria: SearchCriteria, limit: int | None) -> SearchCriteria:
    return replace(criteria, limit=limit)


def _prefix_bounds(prefix: str) -> tuple[str, str]:
    """``"TX-98"`` -> ``("TX-98", "TX-99")``: every string starting with the prefix sorts inside.

    SQLite compares TEXT as UTF-8 bytes, which keeps code-point order, so bumping
    the last character gives the smallest string that no longer has the prefix.
    """
    last = ord(prefix[-1])
    if last >= 0x10FFFF:  # cannot bump the maximum code point; extend instead
        return prefix, prefix + "\U0010ffff"
    following = last + 1
    if 0xD800 <= following <= 0xDFFF:  # skip surrogates, which are not valid in UTF-8
        following = 0xE000
    return prefix, prefix[:-1] + chr(following)
