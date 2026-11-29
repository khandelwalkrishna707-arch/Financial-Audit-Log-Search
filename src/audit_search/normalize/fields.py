"""Clean individual field values: trim text, cast amounts, tidy action types."""

from __future__ import annotations

import json
import math
import re
from datetime import tzinfo
from typing import Any

from audit_search.errors import NormalizationError
from audit_search.models import Transaction
from audit_search.normalize.dates import UTC, normalize_date

_PLAIN_NUMBER = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")
_THOUSANDS = re.compile(r"^[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?$")
_CURRENCY_SYMBOLS = "$€£₹¥₦₱₵"


def clean_text(value: Any) -> str | None:
    """Trim a value to text. Empty strings become ``None``.

    JSON objects such as Fineract's ``{"id": 2, "value": "Repayment"}`` are
    reduced to their ``value`` (or ``code``/``id``) so the useful label is kept.
    """
    if value is None:
        return None
    if isinstance(value, dict):
        for key in ("value", "code", "name", "id"):
            if value.get(key) not in (None, ""):
                return clean_text(value[key])
        return clean_text(json.dumps(value, sort_keys=True))
    if isinstance(value, (list, tuple)):
        return clean_text(json.dumps(list(value)))
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip()
    return text or None


def parse_amount(value: Any) -> float | None:
    """Cast an amount to ``float``. Missing amounts become ``None``.

    Accepts ``1250.5``, ``"1,250.50"``, ``"$1,250.50"``, ``"-75"`` and
    accounting negatives such as ``"(75.00)"``. Anything else is rejected rather
    than silently stored as zero.
    """
    if value is None:
        return None
    if isinstance(value, dict):  # e.g. {"amount": 10, "currency": "USD"}
        keys = ("value", "amount")
        value = next((value[k] for k in keys if value.get(k) not in (None, "")), None)
        if value is None:
            return None
    if isinstance(value, bool):
        raise NormalizationError(f"invalid amount: {value!r}")
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = str(value).strip()
        if not text:
            return None
        negative = text.startswith("(") and text.endswith(")")
        if negative:
            text = text[1:-1].strip()
        sign = ""
        if text[:1] in "+-":
            sign, text = text[0], text[1:]
        text = sign + text.strip(_CURRENCY_SYMBOLS + " ").replace(" ", "")
        if _THOUSANDS.match(text):
            text = text.replace(",", "")
        if not _PLAIN_NUMBER.match(text):
            raise NormalizationError(f"invalid amount: {value!r}")
        number = float(text)
        if negative:
            number = -abs(number)
    if math.isnan(number) or math.isinf(number):
        raise NormalizationError(f"invalid amount: {value!r}")
    return number


def normalize_action(value: Any) -> str | None:
    """Upper-case an action type: ``"Loan disbursement"`` becomes ``"LOAN_DISBURSEMENT"``."""
    text = clean_text(value)
    if text is None:
        return None
    return re.sub(r"[\s\-]+", "_", text).upper()


def normalize_record(
    fields: dict[str, Any],
    *,
    assume_tz: tzinfo = UTC,
    source_file: str | None = None,
    file_hash: str | None = None,
    imported_at: str | None = None,
) -> Transaction:
    """Turn validated canonical fields into a :class:`Transaction`.

    Raises :class:`NormalizationError` if the date or amount cannot be converted.
    """
    transaction_id = clean_text(fields.get("transaction_id"))
    if transaction_id is None:
        raise NormalizationError("missing transaction ID")
    return Transaction(
        transaction_id=transaction_id,
        event_date=normalize_date(fields.get("event_date"), assume_tz),
        account_id=clean_text(fields.get("account_id")),
        action_type=normalize_action(fields.get("action_type")),
        amount=parse_amount(fields.get("amount")),
        user_id=clean_text(fields.get("user_id")),
        source_file=source_file,
        file_hash=file_hash,
        imported_at=imported_at,
    )
