"""Ingestion layer: stream records out of CSV and JSON files and validate them."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from audit_search.errors import IngestError
from audit_search.ingest.csv_parser import iter_csv
from audit_search.ingest.json_parser import iter_json
from audit_search.models import RawRecord, Rejection

CSV_SUFFIXES = {".csv", ".tsv", ".txt"}
JSON_SUFFIXES = {".json", ".jsonl", ".ndjson"}
SUPPORTED_SUFFIXES = CSV_SUFFIXES | JSON_SUFFIXES


def detect_format(path: Path) -> str:
    """Return "csv" or "json" from the file extension, falling back to the first byte."""
    suffix = path.suffix.lower()
    if suffix in CSV_SUFFIXES:
        return "csv"
    if suffix in JSON_SUFFIXES:
        return "json"
    try:
        with path.open("rb") as fh:
            head = fh.read(4096).lstrip(b"\xef\xbb\xbf \t\r\n")
    except OSError as exc:
        raise IngestError(f"cannot read {path}: {exc.strerror or exc}") from None
    return "json" if head[:1] in (b"[", b"{") else "csv"


def iter_records(path: Path, file_format: str = "auto") -> Iterator[RawRecord | Rejection]:
    """Stream raw records (or rejections) from ``path`` in the given or detected format."""
    fmt = detect_format(path) if file_format == "auto" else file_format
    if fmt == "csv":
        return iter_csv(path)
    if fmt == "json":
        return iter_json(path)
    raise IngestError(f"unsupported format {file_format!r}; use csv, json or auto")
