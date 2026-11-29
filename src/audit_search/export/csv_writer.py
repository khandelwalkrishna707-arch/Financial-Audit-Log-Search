"""Write search results to CSV with stable headers and safe quoting.

The file is written to a temporary file in the same folder and then renamed into
place, so a failed export (disk full, permission denied) never leaves a
half-written report behind.
"""

from __future__ import annotations

import csv
import os
import tempfile
from collections.abc import Iterable
from pathlib import Path
from typing import TextIO

from audit_search.errors import ExportError
from audit_search.models import TRANSACTION_FIELDS, Transaction

#: Header row of every export, in this order, always.
EXPORT_COLUMNS: tuple[str, ...] = TRANSACTION_FIELDS

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_TEXT_COLUMNS = frozenset(EXPORT_COLUMNS) - {"amount"}


def format_amount(amount: float | None) -> str:
    """Show cents for ordinary amounts (``1250.00``) and keep extra precision if present."""
    if amount is None:
        return ""
    if round(amount, 2) == amount:
        return f"{amount:.2f}"
    return repr(amount)


def _cells(record: Transaction, excel_safe: bool) -> list[str]:
    cells = []
    for column in EXPORT_COLUMNS:
        value = getattr(record, column)
        if column == "amount":
            cells.append(format_amount(value))
            continue
        text = "" if value is None else str(value)
        if excel_safe and column in _TEXT_COLUMNS and text.startswith(_FORMULA_PREFIXES):
            text = "'" + text  # stop spreadsheet apps from running it as a formula
        cells.append(text)
    return cells


def write_rows(fh: TextIO, records: Iterable[Transaction], *, excel_safe: bool = False) -> int:
    """Write the header and ``records`` to an open text stream. Return the row count."""
    writer = csv.writer(fh, quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
    writer.writerow(EXPORT_COLUMNS)
    count = 0
    for record in records:
        writer.writerow(_cells(record, excel_safe))
        count += 1
    return count


def write_csv(
    records: Iterable[Transaction],
    path: str | Path,
    *,
    overwrite: bool = False,
    excel_safe: bool = False,
) -> int:
    """Export ``records`` to ``path`` and return the number of data rows written.

    Refuses to replace an existing file unless ``overwrite`` is True, so an earlier
    evidence extract is never lost by accident. Missing parent folders are created.
    """
    target = Path(path).expanduser()
    if target.is_dir():
        raise ExportError(f"export path is a folder: {target}")
    if target.exists() and not overwrite:
        raise ExportError(f"{target} already exists; use --force to overwrite it")
    tmp_name = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".export-", suffix=".csv", dir=target.parent)
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as fh:
            count = write_rows(fh, records, excel_safe=excel_safe)
        os.replace(tmp_name, target)
        tmp_name = None
    except OSError as exc:
        raise ExportError(f"cannot write {target}: {exc.strerror or exc}") from None
    finally:
        if tmp_name and os.path.exists(tmp_name):
            os.unlink(tmp_name)
    return count
