import pytest

from audit_search.ingest.validator import map_fields, validate
from audit_search.models import RawRecord, Rejection


@pytest.mark.parametrize(
    "header",
    ["transaction_id", "Transaction ID", "transactionId", "TRANSACTION-ID", "txn_id", "TxID"],
)
def test_transaction_id_aliases(header):
    assert map_fields({header: "TX-1"}) == {"transaction_id": "TX-1"}


def test_fineract_style_keys_are_mapped():
    mapped = map_fields(
        {"transactionId": "T", "madeOnDate": [2026, 1, 1], "accountNo": "A",
         "actionName": "CREATE", "maker": "mifos", "officeName": "Head Office"}
    )
    assert mapped == {"transaction_id": "T", "event_date": [2026, 1, 1], "account_id": "A",
                      "action_type": "CREATE", "user_id": "mifos"}


def test_first_non_empty_alias_wins():
    assert map_fields({"date": "", "timestamp": "2026-01-01", "event_date": "2027-01-01"}) == {
        "event_date": "2026-01-01"
    }


def test_none_keys_are_ignored():
    assert map_fields({None: ["extra"], "amount": "1"}) == {"amount": "1"}


def test_validate_accepts_complete_records():
    fields = validate(RawRecord("line 2", {"transaction_id": "TX-1", "date": "2026-01-01"}))
    assert fields == {"transaction_id": "TX-1", "event_date": "2026-01-01"}


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        ({"date": "2026-01-01"}, "missing transaction ID"),
        ({"transaction_id": "TX-1", "date": "  "}, "missing date"),
        ({"amount": 1}, "missing transaction ID and date"),
    ],
)
def test_validate_rejects_missing_required_fields(data, reason):
    result = validate(RawRecord("line 9", data))
    assert result == Rejection("line 9", reason)
