"""Map source column names to canonical fields and reject rows missing required keys.

Exports from Apache Fineract, Mifos and spreadsheets name the same column in
different ways ("Transaction ID", "transactionId", "txn_id"). Header names are
compared after lower-casing and removing spaces, underscores and hyphens.
"""

from __future__ import annotations

import re
from typing import Any

from audit_search.models import RawRecord, Rejection

REQUIRED_FIELDS = ("transaction_id", "event_date")

FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "transaction_id": ("transaction_id", "transactionid", "txn_id", "txnid", "tx_id", "txid",
                       "transaction", "transaction_ref"),
    "event_date": ("event_date", "eventdate", "date", "timestamp", "event_time", "datetime",
                   "transaction_date", "made_on_date", "created_at", "createdat", "occurred_at"),
    "account_id": ("account_id", "accountid", "account_no", "accountno", "account_number",
                   "account"),
    "action_type": ("action_type", "actiontype", "action", "action_name", "transaction_type",
                    "type", "event_type"),
    "amount": ("amount", "transaction_amount", "txn_amount"),
    "user_id": ("user_id", "userid", "user", "maker", "maker_id", "made_by", "username",
                "processed_by"),
}


def _squash(name: str) -> str:
    return re.sub(r"[\s_\-]+", "", str(name)).lower()


_LOOKUP: dict[str, str] = {
    _squash(alias): canonical for canonical, aliases in FIELD_ALIASES.items() for alias in aliases
}


def map_fields(data: dict[str, Any]) -> dict[str, Any]:
    """Return ``data`` keyed by canonical field name. Unknown columns are ignored.

    When two source columns map to the same field, the first non-empty one wins.
    """
    mapped: dict[str, Any] = {}
    for key, value in data.items():
        if key is None:
            continue
        canonical = _LOOKUP.get(_squash(key))
        if canonical and _is_blank(mapped.get(canonical)):
            mapped[canonical] = value
    return mapped


def validate(record: RawRecord) -> dict[str, Any] | Rejection:
    """Return canonical fields, or a :class:`Rejection` naming the missing required keys."""
    fields = map_fields(record.data)
    missing = [name for name in REQUIRED_FIELDS if _is_blank(fields.get(name))]
    if missing:
        labels = {"transaction_id": "transaction ID", "event_date": "date"}
        return Rejection(record.location, "missing " + " and ".join(labels[m] for m in missing))
    return fields


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())
