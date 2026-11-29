"""Stream CSV audit logs row by row, so large files never load into memory at once."""

from __future__ import annotations

import csv
import sys
from collections.abc import Iterator
from pathlib import Path

from audit_search.errors import IngestError
from audit_search.models import RawRecord, Rejection

_CANDIDATE_DELIMITERS = ",;\t|"

# Allow long free-text cells (the default limit is 128 KiB).
csv.field_size_limit(min(sys.maxsize, 2**31 - 1))


def detect_delimiter(header_line: str, suffix: str = "") -> str:
    """Pick the delimiter that occurs most often in the header line (comma by default)."""
    if suffix.lower() == ".tsv":
        return "\t"
    counts = {d: header_line.count(d) for d in _CANDIDATE_DELIMITERS}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] > 0 else ","


def iter_csv(path: Path) -> Iterator[RawRecord | Rejection]:
    """Yield one :class:`RawRecord` per data row, or a :class:`Rejection` for a broken row.

    A row whose column count differs from the header is rejected instead of being
    guessed at, because padding or truncating it would shift values into the wrong
    columns. Empty cells are fine: they are treated as missing fields.
    """
    try:
        fh = path.open(newline="", encoding="utf-8-sig")
    except OSError as exc:
        raise IngestError(f"cannot open {path}: {exc.strerror or exc}") from None
    with fh:
        try:
            first_line = fh.readline()
            fh.seek(0)
            reader = csv.reader(fh, delimiter=detect_delimiter(first_line, path.suffix))
            header = next(reader, None)
        except UnicodeDecodeError as exc:
            raise _not_utf8(path, exc) from None
        except csv.Error as exc:
            raise IngestError(f"{path.name}: cannot read CSV header: {exc}") from None
        if header is None:
            return
        header = [name.strip() for name in header]
        if not any(header):
            raise IngestError(f"{path.name}: the first line must be a header row")

        while True:
            try:
                row = next(reader)
            except StopIteration:
                return
            except csv.Error as exc:
                yield Rejection(f"line {reader.line_num}", f"unreadable CSV row: {exc}")
                continue
            except UnicodeDecodeError as exc:
                raise _not_utf8(path, exc) from None

            if not row or all(not cell.strip() for cell in row):
                continue  # blank line
            location = f"line {reader.line_num}"
            if len(row) != len(header):
                yield Rejection(
                    location, f"malformed row: expected {len(header)} columns, found {len(row)}"
                )
                continue
            yield RawRecord(location, dict(zip(header, row, strict=True)))


def _not_utf8(path: Path, exc: UnicodeDecodeError) -> IngestError:
    return IngestError(f"{path.name}: file is not valid UTF-8 ({exc.reason}); re-save it as UTF-8")
