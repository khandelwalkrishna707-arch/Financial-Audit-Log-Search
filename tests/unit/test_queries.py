import pytest

from audit_search.errors import QueryError
from audit_search.models import Transaction
from audit_search.search.queries import (
    SearchCriteria,
    _prefix_bounds,
    build_criteria,
    build_query,
    find_by_id,
    find_in_range,
    query_plan,
    search,
    stats,
    with_limit,
)
from audit_search.storage.database import insert_batch
from audit_search.storage.duplicates import DuplicatePolicy

RECORDS = [
    Transaction("TX-100", "2026-01-01T00:00:00Z", "ACC-1", "DEPOSIT", 100.0, "u1"),
    Transaction("TX-101", "2026-01-15T12:00:00Z", "ACC-2", "WITHDRAWAL", 50.0, "u2"),
    Transaction("TX-102", "2026-03-31T23:59:59Z", "ACC-1", "DEPOSIT", 5000.0, "u1"),
    Transaction("TX-200", "2026-04-01T00:00:00Z", "ACC-3", "FEE", 2.5, "u3"),
    Transaction("TX-100", "2026-02-01T00:00:00Z", "ACC-1", "REVERSAL", -100.0, "u2"),
    Transaction("tx-100", "2026-02-02T00:00:00Z", "ACC-9", "DEPOSIT", 1.0, "u9"),
    Transaction("TX_1%", "2026-02-03T00:00:00Z", None, None, None, None),
    Transaction("TX-1", "2026-01-15T12:00:00Z", "ACC-5", "DEPOSIT", None, "u5"),
]


@pytest.fixture
def db(conn):
    insert_batch(conn, RECORDS, DuplicatePolicy.SKIP)
    return conn


def ids(records):
    return [(r.transaction_id, r.event_date[:10]) for r in records]


def test_exact_id_returns_every_event_of_that_transaction_in_order(db):
    assert ids(find_by_id(db, "TX-100")) == [("TX-100", "2026-01-01"), ("TX-100", "2026-02-01")]


def test_exact_id_is_case_sensitive_and_trimmed(db):
    assert ids(find_by_id(db, "  tx-100 ")) == [("tx-100", "2026-02-02")]
    assert find_by_id(db, "TX-10") == []


def test_prefix_lookup(db):
    assert {r.transaction_id for r in find_by_id(db, "TX-1", prefix=True)} == {
        "TX-1", "TX-100", "TX-101", "TX-102"}
    assert {r.transaction_id for r in find_by_id(db, "TX-2", prefix=True)} == {"TX-200"}


def test_prefix_wildcard_characters_are_literal(db):
    assert [r.transaction_id for r in find_by_id(db, "TX_", prefix=True)] == ["TX_1%"]
    assert find_by_id(db, "TX%", prefix=True) == []


def test_range_is_inclusive_and_sorted(db):
    results = find_in_range(db, "2026-01-01", "2026-03-31")
    assert ids(results) == [
        ("TX-100", "2026-01-01"), ("TX-1", "2026-01-15"), ("TX-101", "2026-01-15"),
        ("TX-100", "2026-02-01"), ("tx-100", "2026-02-02"), ("TX_1%", "2026-02-03"),
        ("TX-102", "2026-03-31"),
    ]


def test_range_with_exact_times(db):
    assert ids(find_in_range(db, "2026-03-31T23:59:59Z", "2026-04-01T00:00:00Z")) == [
        ("TX-102", "2026-03-31"), ("TX-200", "2026-04-01")]
    assert find_in_range(db, "2026-03-31 23:59:58", "2026-03-31 23:59:58") == []


def test_range_dates_in_other_formats_match(db):
    assert len(find_in_range(db, "01/01/2026", "31/03/2026")) == 7


def test_range_requires_both_bounds(db):
    with pytest.raises(QueryError, match="both"):
        find_in_range(db, "2026-01-01", "")


def test_filters(db):
    assert ids(find_in_range(db, "2026-01-01", "2026-12-31", action_type="deposit",
                             user_id="u1")) == [("TX-100", "2026-01-01"), ("TX-102", "2026-03-31")]
    assert ids(search(db, build_criteria(account_id="ACC-3"))) == [("TX-200", "2026-04-01")]
    amounts = [r.amount for r in search(db, build_criteria(min_amount="50", max_amount="100"))]
    assert amounts == [100.0, 50.0]
    assert len(search(db, build_criteria(min_amount="1,000"))) == 1


def test_open_ended_ranges(db):
    assert len(search(db, build_criteria(date_from="2026-03-31"))) == 2
    assert len(search(db, build_criteria(date_to="2026-01-01"))) == 1


def test_limit(db):
    assert len(search(db, build_criteria(limit="2"))) == 2
    assert search(db, with_limit(build_criteria(), 1))[0].transaction_id == "TX-100"


def test_no_criteria_returns_everything(db):
    assert len(search(db, SearchCriteria())) == len(RECORDS)
    assert SearchCriteria(limit=3).is_empty() and not build_criteria(user_id="u").is_empty()


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"transaction_id": " ", "prefix": True}, "prefix must not be empty"),
        ({"date_from": "2026-05-01", "date_to": "2026-01-01"}, "after end date"),
        ({"date_from": "someday"}, "invalid date"),
        ({"min_amount": "abc"}, "invalid amount"),
        ({"min_amount": "10", "max_amount": "5"}, "greater than maximum"),
        ({"limit": "ten"}, "whole number"),
        ({"limit": "0"}, "at least 1"),
    ],
)
def test_invalid_criteria(kwargs, message):
    with pytest.raises(QueryError, match=message):
        build_criteria(**kwargs)


def test_queries_use_the_indexes(db):
    assert "idx_tx_id" in query_plan(db, build_criteria(transaction_id="TX-1"))
    assert "idx_tx_id" in query_plan(db, build_criteria(transaction_id="TX-1", prefix=True))
    plan = query_plan(db, build_criteria(date_from="2026-01-01", date_to="2026-02-01"))
    assert "idx_tx_date" in plan


def test_only_placeholders_carry_values():
    sql, params = build_query(build_criteria(transaction_id="x' OR '1'='1", user_id="u",
                                             date_from="2026-01-01", date_to="2026-01-02",
                                             limit=5))
    assert "x'" not in sql and "2026" not in sql
    assert sql.count("?") == len(params)


def test_prefix_bounds():
    assert _prefix_bounds("TX-98") == ("TX-98", "TX-99")
    assert _prefix_bounds("a퟿") == ("a퟿", "a")
    assert _prefix_bounds("a\U0010ffff") == ("a\U0010ffff", "a\U0010ffff\U0010ffff")


def test_stats(db, conn):
    info = stats(db)
    assert info["records"] == 8 and info["transactions"] == 7
    assert info["earliest"] == "2026-01-01T00:00:00Z" and info["latest"] == "2026-04-01T00:00:00Z"
    assert info["actions"]["DEPOSIT"] == 4 and info["actions"]["(none)"] == 1


def test_stats_on_an_empty_database(conn):
    assert stats(conn) == {"records": 0, "transactions": 0, "earliest": None, "latest": None,
                           "files": 0, "actions": {}}
