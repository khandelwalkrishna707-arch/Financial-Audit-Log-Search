import math

import pytest

from audit_search.errors import NormalizationError
from audit_search.normalize.fields import (
    clean_text,
    normalize_action,
    normalize_record,
    parse_amount,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, None),
        ("", None),
        ("   ", None),
        ("  ACC-1 ", "ACC-1"),
        (1001, "1001"),
        (1001.0, "1001"),
        (10.5, "10.5"),
        (True, "true"),
        ({"id": 2, "code": "loan.repayment", "value": "Repayment"}, "Repayment"),
        ({"id": 2, "code": "loan.repayment"}, "loan.repayment"),
        ({"other": 1}, '{"other": 1}'),
        ([1, 2], "[1, 2]"),
    ],
)
def test_clean_text(raw, expected):
    assert clean_text(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, None),
        ("", None),
        ("  ", None),
        (12, 12.0),
        (12.5, 12.5),
        ("1250.50", 1250.5),
        ("1,250.50", 1250.5),
        ("12,345,678.9", 12345678.9),
        ("$1,250.50", 1250.5),
        ("₹ 500", 500.0),
        ("-75", -75.0),
        ("-$75.00", -75.0),
        ("+5", 5.0),
        ("(75.00)", -75.0),
        (".5", 0.5),
        ({"value": "10.25"}, 10.25),
        ({}, None),
    ],
)
def test_parse_amount(raw, expected):
    assert parse_amount(raw) == expected


@pytest.mark.parametrize(
    "raw", ["ten", "1.2.3", "12,34", "5,00", "nan", "inf", "1e5", True, math.nan, math.inf, "--5"]
)
def test_parse_amount_rejects_non_numbers(raw):
    with pytest.raises(NormalizationError, match="invalid amount"):
        parse_amount(raw)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("deposit", "DEPOSIT"),
        ("  Loan Disbursement ", "LOAN_DISBURSEMENT"),
        ("write-off", "WRITE_OFF"),
        ({"value": "Repayment"}, "REPAYMENT"),
        ("", None),
        (None, None),
    ],
)
def test_normalize_action(raw, expected):
    assert normalize_action(raw) == expected


def test_normalize_record_builds_a_transaction():
    record = normalize_record(
        {
            "transaction_id": " TX-1 ",
            "event_date": "14/03/2026 09:30",
            "account_id": 7,
            "action_type": "deposit",
            "amount": "1,000.00",
            "user_id": "u1",
        },
        source_file="a.csv",
        file_hash="abc",
        imported_at="2026-11-29T00:00:00Z",
    )
    assert record.transaction_id == "TX-1"
    assert record.event_date == "2026-03-14T09:30:00Z"
    assert record.account_id == "7"
    assert record.action_type == "DEPOSIT"
    assert record.amount == 1000.0
    assert record.source_file == "a.csv"
    assert record.key == ("TX-1", "2026-03-14T09:30:00Z")


def test_normalize_record_tolerates_missing_optional_fields():
    record = normalize_record({"transaction_id": "TX-1", "event_date": "2026-01-01"})
    assert record.account_id is None and record.amount is None and record.action_type is None


def test_normalize_record_requires_an_id():
    with pytest.raises(NormalizationError, match="missing transaction ID"):
        normalize_record({"transaction_id": "  ", "event_date": "2026-01-01"})
