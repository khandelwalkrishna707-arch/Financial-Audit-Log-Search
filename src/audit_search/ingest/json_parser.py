"""Stream JSON audit logs record by record.

Supported layouts:

* a top-level array of objects ``[{...}, {...}]`` (streamed element by element);
* JSON Lines / concatenated objects, one record per line (streamed);
* a wrapper object such as Fineract's ``{"totalFilteredRecords": 2, "pageItems": [...]}``
  (the wrapper is loaded whole, then its record list is yielded);
* a single object, treated as one record.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any, TextIO

from audit_search.errors import IngestError
from audit_search.models import RawRecord, Rejection

CHUNK_SIZE = 64 * 1024
_WRAPPER_KEYS = ("pageItems", "records", "data", "items", "events", "transactions", "results")


class _JsonStream:
    """A minimal incremental reader built on ``json.JSONDecoder.raw_decode``."""

    def __init__(self, fh: TextIO) -> None:
        self._fh = fh
        self._decoder = json.JSONDecoder()
        self._buf = ""
        self._pos = 0
        self._eof = False

    def _fill(self) -> bool:
        if self._eof:
            return False
        chunk = self._fh.read(CHUNK_SIZE)
        if not chunk:
            self._eof = True
            return False
        if self._pos > CHUNK_SIZE:  # drop consumed text so memory stays flat
            self._buf, self._pos = self._buf[self._pos :], 0
        self._buf += chunk
        return True

    def peek(self) -> str:
        """Skip whitespace and return the next character ("" at end of input)."""
        while True:
            while self._pos < len(self._buf) and self._buf[self._pos] in " \t\r\n":
                self._pos += 1
            if self._pos < len(self._buf):
                return self._buf[self._pos]
            if not self._fill():
                return ""

    def take(self) -> str:
        char = self.peek()
        self._pos += 1
        return char

    def value(self) -> Any:
        """Decode the next complete JSON value."""
        self.peek()
        while True:
            try:
                result, end = self._decoder.raw_decode(self._buf, self._pos)
            except json.JSONDecodeError as exc:
                if self._fill():
                    continue
                raise exc
            # A value that ends exactly at the buffer edge may be cut short (e.g. a number).
            if end == len(self._buf) and self._fill():
                continue
            self._pos = end
            return result


def iter_json(path: Path) -> Iterator[RawRecord | Rejection]:
    """Yield one :class:`RawRecord` per JSON object, or a :class:`Rejection`."""
    try:
        fh = path.open(encoding="utf-8-sig")
    except OSError as exc:
        raise IngestError(f"cannot open {path}: {exc.strerror or exc}") from None
    with fh:
        stream = _JsonStream(fh)
        try:
            first = stream.peek()
            if first == "":
                return
            if first == "[":
                yield from _iter_array(stream)
            else:
                yield from _iter_values(stream)
        except UnicodeDecodeError as exc:
            raise IngestError(
                f"{path.name}: file is not valid UTF-8 ({exc.reason}); re-save it as UTF-8"
            ) from None


def _iter_array(stream: _JsonStream) -> Iterator[RawRecord | Rejection]:
    stream.take()  # "["
    index = 0
    if stream.peek() == "]":
        return
    while True:
        index += 1
        location = f"record {index}"
        try:
            item = stream.value()
        except json.JSONDecodeError as exc:
            yield Rejection(location, f"malformed JSON ({exc.msg}); rest of file skipped")
            return
        yield _as_record(location, item)
        separator = stream.take()
        if separator == "]":
            return
        if separator != ",":
            yield Rejection(
                f"record {index + 1}",
                "malformed JSON (expected ',' or ']' between records); rest of file skipped",
            )
            return


def _iter_values(stream: _JsonStream) -> Iterator[RawRecord | Rejection]:
    index = 0
    while stream.peek():
        index += 1
        location = f"record {index}"
        try:
            item = stream.value()
        except json.JSONDecodeError as exc:
            yield Rejection(location, f"malformed JSON ({exc.msg}); rest of file skipped")
            return
        if index == 1:
            if not stream.peek():  # a single document: maybe a wrapper object
                records = _unwrap(item)
                if records is not None:
                    for n, record in enumerate(records, start=1):
                        yield _as_record(f"record {n}", record)
                    return
        yield _as_record(location, item)


def _unwrap(document: Any) -> list[Any] | None:
    if not isinstance(document, dict):
        return None
    for key in _WRAPPER_KEYS:
        if isinstance(document.get(key), list):
            return document[key]
    lists = [v for v in document.values() if isinstance(v, list) and v and isinstance(v[0], dict)]
    return lists[0] if len(lists) == 1 else None


def _as_record(location: str, item: Any) -> RawRecord | Rejection:
    if not isinstance(item, dict):
        return Rejection(location, f"record is not a JSON object (got {type(item).__name__})")
    return RawRecord(location, item)
