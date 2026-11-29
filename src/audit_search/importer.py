"""Import pipeline: read file -> validate -> normalise -> store in batches.

This is the service the CLI, menu and dashboard call. Each layer it uses can be
tested on its own; this module only wires them together and counts the results.
"""

from __future__ import annotations

import hashlib
import sqlite3
import time
from collections.abc import Iterator
from datetime import datetime, timezone, tzinfo
from pathlib import Path

from audit_search import config
from audit_search.errors import IngestError, NormalizationError
from audit_search.ingest import SUPPORTED_SUFFIXES, detect_format, iter_records
from audit_search.ingest.validator import validate
from audit_search.models import ImportSummary, Rejection, Transaction
from audit_search.normalize.dates import ISO_UTC_FORMAT, UTC
from audit_search.normalize.fields import normalize_record
from audit_search.storage.database import insert_batch, previous_import, record_import
from audit_search.storage.duplicates import DuplicatePolicy


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def import_file(
    conn: sqlite3.Connection,
    path: str | Path,
    policy: DuplicatePolicy | str = DuplicatePolicy.SKIP,
    *,
    file_format: str = "auto",
    assume_tz: tzinfo = UTC,
    batch_size: int = config.BATCH_SIZE,
) -> ImportSummary:
    """Import one CSV or JSON audit log and return its summary.

    Bad rows are counted and described, never fatal. Rows are committed in
    batches of ``batch_size``; if the file itself becomes unreadable part-way
    through, the batches already committed stay, and re-running the import with
    the ``skip`` policy safely completes it.
    """
    source = Path(path).expanduser()
    if not source.exists():
        raise IngestError(f"file not found: {source}")
    if not source.is_file():
        raise IngestError(f"not a file: {source}")
    policy = DuplicatePolicy.parse(policy)
    started = time.perf_counter()
    imported_at = datetime.now(timezone.utc).strftime(ISO_UTC_FORMAT)

    try:
        file_hash = file_sha256(source)
    except OSError as exc:
        raise IngestError(f"cannot read {source}: {exc.strerror or exc}") from None
    fmt = detect_format(source) if file_format == "auto" else file_format
    summary = ImportSummary(
        source_file=source.name,
        file_hash=file_hash,
        file_format=fmt,
        policy=policy.value,
        previously_imported_at=previous_import(conn, file_hash),
    )

    batch: list[Transaction] = []
    for item in _normalised(source, fmt, summary, assume_tz, file_hash, imported_at):
        batch.append(item)
        if len(batch) >= batch_size:
            _flush(conn, batch, policy, summary)
    _flush(conn, batch, policy, summary)

    summary.elapsed_seconds = time.perf_counter() - started
    record_import(conn, summary, imported_at)
    return summary


def import_paths(
    conn: sqlite3.Connection,
    paths: list[str | Path],
    policy: DuplicatePolicy | str = DuplicatePolicy.SKIP,
    **options: object,
) -> list[ImportSummary]:
    """Import several files and/or folders (each folder's supported files, sorted by name)."""
    files: list[Path] = []
    for raw in paths:
        path = Path(raw).expanduser()
        if path.is_dir():
            found = sorted(
                p for p in path.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES
            )
            if not found:
                raise IngestError(f"no .csv or .json files found in {path}")
            files.extend(found)
        else:
            files.append(path)
    return [import_file(conn, f, policy, **options) for f in files]  # type: ignore[arg-type]


def _normalised(
    source: Path,
    fmt: str,
    summary: ImportSummary,
    assume_tz: tzinfo,
    file_hash: str,
    imported_at: str,
) -> Iterator[Transaction]:
    for item in iter_records(source, fmt):
        summary.read += 1
        if isinstance(item, Rejection):
            _reject(summary, item)
            continue
        fields = validate(item)
        if isinstance(fields, Rejection):
            _reject(summary, fields)
            continue
        try:
            yield normalize_record(
                fields,
                assume_tz=assume_tz,
                source_file=source.name,
                file_hash=file_hash,
                imported_at=imported_at,
            )
        except NormalizationError as exc:
            _reject(summary, Rejection(item.location, str(exc)))


def _reject(summary: ImportSummary, rejection: Rejection) -> None:
    summary.rejected += 1
    if len(summary.rejections) < config.MAX_REJECTIONS_KEPT:
        summary.rejections.append(rejection)


def _flush(
    conn: sqlite3.Connection,
    batch: list[Transaction],
    policy: DuplicatePolicy,
    summary: ImportSummary,
) -> None:
    if not batch:
        return
    result = insert_batch(conn, batch, policy)
    summary.inserted += result.inserted
    summary.duplicates += result.duplicates
    summary.updated += result.updated
    batch.clear()
