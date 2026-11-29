import sqlite3

import pytest

from audit_search.errors import AuditSearchError, StorageError
from audit_search.models import ImportSummary, Transaction
from audit_search.storage.database import (
    SCHEMA_VERSION,
    connect,
    insert_batch,
    previous_import,
    recent_imports,
    record_import,
)
from audit_search.storage.duplicates import DuplicatePolicy


def tx(tx_id="TX-1", date="2026-01-01T00:00:00Z", **kw):
    return Transaction(transaction_id=tx_id, event_date=date, **kw)


def rows(conn):
    return conn.execute(
        "SELECT transaction_id, event_date, amount, source_file FROM audit_events ORDER BY id"
    ).fetchall()


def test_schema_tables_and_indexes(conn):
    names = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master")}
    assert {"audit_events", "import_runs", "idx_tx_id", "idx_tx_date",
            "idx_user", "idx_action"} <= names
    assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION


def test_connect_creates_a_file_and_reopens_it(tmp_path):
    path = tmp_path / "audit.db"
    conn = connect(path)
    insert_batch(conn, [tx()], DuplicatePolicy.SKIP)
    conn.close()
    again = connect(path)
    assert len(rows(again)) == 1
    again.close()


def test_connect_rejects_missing_folder(tmp_path):
    with pytest.raises(StorageError, match="does not exist"):
        connect(tmp_path / "nope" / "audit.db")


def test_connect_rejects_non_database_files(tmp_path):
    path = tmp_path / "notes.db"
    path.write_text("this is not sqlite " * 100)
    with pytest.raises(StorageError, match="cannot open database"):
        connect(path)


def test_connect_rejects_newer_schema(tmp_path):
    path = tmp_path / "future.db"
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA user_version = 99")
    raw.close()
    with pytest.raises(StorageError, match="newer version"):
        connect(path)


def test_insert_counts_new_rows_and_duplicates(conn):
    batch = [tx("TX-1"), tx("TX-2"), tx("TX-1"), tx("TX-1", "2026-01-02T00:00:00Z")]
    result = insert_batch(conn, batch, DuplicatePolicy.SKIP)
    assert (result.inserted, result.duplicates, result.updated) == (3, 1, 0)
    assert len(rows(conn)) == 3


def test_skip_policy_keeps_the_stored_row(conn):
    insert_batch(conn, [tx(amount=10.0, source_file="a.csv")], DuplicatePolicy.SKIP)
    result = insert_batch(conn, [tx(amount=99.0, source_file="b.csv")], DuplicatePolicy.SKIP)
    assert result.duplicates == 1 and result.updated == 0
    assert tuple(rows(conn)[0]) == ("TX-1", "2026-01-01T00:00:00Z", 10.0, "a.csv")


def test_update_policy_overwrites_changed_rows_only(conn):
    insert_batch(conn, [tx(amount=10.0, source_file="a.csv")], DuplicatePolicy.SKIP)
    same = insert_batch(conn, [tx(amount=10.0, source_file="b.csv")], DuplicatePolicy.UPDATE)
    assert (same.duplicates, same.updated) == (1, 0)
    assert rows(conn)[0]["source_file"] == "a.csv"
    changed = insert_batch(conn, [tx(amount=99.0, source_file="c.csv")], DuplicatePolicy.UPDATE)
    assert (changed.duplicates, changed.updated) == (1, 1)
    assert tuple(rows(conn)[0]) == ("TX-1", "2026-01-01T00:00:00Z", 99.0, "c.csv")


def test_update_policy_handles_null_fields(conn):
    insert_batch(conn, [tx(amount=None)], DuplicatePolicy.SKIP)
    assert insert_batch(conn, [tx(amount=None)], DuplicatePolicy.UPDATE).updated == 0
    assert insert_batch(conn, [tx(amount=5.0)], DuplicatePolicy.UPDATE).updated == 1


@pytest.mark.parametrize(
    ("raw", "policy"),
    [("skip", DuplicatePolicy.SKIP), (" UPDATE ", DuplicatePolicy.UPDATE),
     (DuplicatePolicy.UPDATE, DuplicatePolicy.UPDATE)],
)
def test_policy_parse(raw, policy):
    assert DuplicatePolicy.parse(raw) is policy


def test_policy_parse_rejects_unknown_values():
    with pytest.raises(AuditSearchError, match="skip"):
        DuplicatePolicy.parse("replace")


def test_import_runs_are_recorded(conn):
    assert previous_import(conn, "abc") is None
    summary = ImportSummary(source_file="a.csv", file_hash="abc", read=3, inserted=2, rejected=1)
    record_import(conn, summary, "2026-11-01T00:00:00Z")
    record_import(conn, summary, "2026-11-02T00:00:00Z")
    assert previous_import(conn, "abc") == "2026-11-02T00:00:00Z"
    latest = recent_imports(conn, limit=1)
    assert len(latest) == 1 and latest[0]["rows_read"] == 3


def test_rows_violating_constraints_are_never_stored(conn):
    bad = Transaction(transaction_id=None, event_date="2026-01-01T00:00:00Z")  # type: ignore[arg-type]
    result = insert_batch(conn, [tx("TX-9"), bad], DuplicatePolicy.SKIP)
    assert result.inserted == 1
    assert [r["transaction_id"] for r in rows(conn)] == ["TX-9"]
