import csv

import pytest

from audit_search.errors import IngestError
from audit_search.ingest import detect_format, iter_records
from audit_search.ingest.csv_parser import detect_delimiter, iter_csv
from audit_search.models import RawRecord, Rejection


def split(items):
    records = [i for i in items if isinstance(i, RawRecord)]
    rejections = [i for i in items if isinstance(i, Rejection)]
    return records, rejections


def test_valid_file_streams_every_row(fixtures):
    items = list(iter_csv(fixtures / "valid.csv"))
    records, rejections = split(items)
    assert len(records) == 5 and not rejections
    assert records[0].location == "line 2"
    assert records[1].data["amount"] == "1,250.75"


def test_iter_csv_is_lazy(fixtures):
    iterator = iter_csv(fixtures / "valid.csv")
    assert next(iterator).data["transaction_id"] == "TX-1001"


def test_wrong_column_counts_are_rejected_not_shifted(fixtures):
    records, rejections = split(list(iter_csv(fixtures / "corrupted.csv")))
    reasons = {r.location: r.reason for r in rejections}
    assert reasons["line 6"] == "malformed row: expected 6 columns, found 2"
    assert reasons["line 8"] == "malformed row: expected 6 columns, found 7"
    # quoted comma stays inside its cell; the blank line is skipped
    assert records[-1].data["action_type"] == "Note, with comma"
    assert len(records) == 6


def test_bom_and_semicolon_delimiter(write_file):
    path = write_file("bom.csv", "﻿transaction_id;event_date\nTX-1;2026-01-01\n")
    (record,) = list(iter_csv(path))
    assert record.data == {"transaction_id": "TX-1", "event_date": "2026-01-01"}


def test_quoted_newlines_stay_in_one_cell(write_file):
    path = write_file("multi.csv", 'transaction_id,note\nTX-1,"line one\nline two"\nTX-2,x\n')
    records, _ = split(list(iter_csv(path)))
    assert records[0].data["note"] == "line one\nline two"
    assert records[1].location == "line 4"


@pytest.mark.parametrize(
    ("header", "suffix", "expected"),
    [("a,b,c", ".csv", ","), ("a;b;c", ".csv", ";"), ("a\tb", ".csv", "\t"),
     ("a|b|c", ".csv", "|"), ("single", ".csv", ","), ("a,b", ".tsv", "\t")],
)
def test_detect_delimiter(header, suffix, expected):
    assert detect_delimiter(header, suffix) == expected


def test_empty_and_header_only_files_yield_nothing(write_file):
    assert list(iter_csv(write_file("empty.csv", ""))) == []
    assert list(iter_csv(write_file("header.csv", "transaction_id,event_date\n"))) == []


def test_blank_header_is_an_error(write_file):
    with pytest.raises(IngestError, match="header"):
        list(iter_csv(write_file("noheader.csv", ",,\nTX-1,2026-01-01,1\n")))


def test_invalid_utf8_raises_ingest_error(write_file):
    path = write_file("latin1.csv", b"transaction_id,user\nTX-1,Jos\xe9\n")
    with pytest.raises(IngestError, match="UTF-8"):
        list(iter_csv(path))


def test_invalid_utf8_in_header_raises_ingest_error(write_file):
    with pytest.raises(IngestError, match="UTF-8"):
        list(iter_csv(write_file("bad.csv", b"transacti\xffon_id\n")))


def test_invalid_utf8_after_the_first_chunk(write_file):
    content = b"transaction_id,user\n" + b"TX-1,ok\n" * 5000 + b"TX-2,Jos\xe9\n"
    path = write_file("late.csv", content)
    with pytest.raises(IngestError, match="UTF-8"):
        list(iter_csv(path))


def test_missing_file_raises_ingest_error(tmp_path):
    with pytest.raises(IngestError, match="cannot open"):
        list(iter_csv(tmp_path / "nope.csv"))


def test_unreadable_row_is_rejected_and_parsing_continues(write_file, monkeypatch):
    path = write_file("big.csv", "transaction_id,note\nTX-1," + "x" * 50 + "\nTX-2,ok\n")
    old = csv.field_size_limit()
    csv.field_size_limit(20)
    try:
        records, rejections = split(list(iter_csv(path)))
    finally:
        csv.field_size_limit(old)
    assert "unreadable CSV row" in rejections[0].reason
    assert [r.data["transaction_id"] for r in records] == ["TX-2"]


@pytest.mark.parametrize(
    ("name", "content", "expected"),
    [("a.csv", "x", "csv"), ("a.TSV", "x", "csv"), ("a.json", "x", "json"),
     ("a.ndjson", "x", "json"), ("a.log", "  [{}]", "json"), ("a.log", "﻿{}", "json"),
     ("a.dat", "id,date", "csv")],
)
def test_detect_format(write_file, name, content, expected):
    assert detect_format(write_file(name, content)) == expected


def test_detect_format_unreadable(tmp_path):
    with pytest.raises(IngestError):
        detect_format(tmp_path / "missing.log")


def test_iter_records_dispatch(fixtures):
    assert len(list(iter_records(fixtures / "valid.csv"))) == 5
    assert len(list(iter_records(fixtures / "valid.json", "json"))) == 3
    with pytest.raises(IngestError, match="unsupported format"):
        iter_records(fixtures / "valid.csv", "xml")
