import pytest

from audit_search.errors import IngestError
from audit_search.ingest import json_parser
from audit_search.ingest.json_parser import iter_json
from audit_search.models import RawRecord, Rejection


def records_of(items):
    return [i for i in items if isinstance(i, RawRecord)]


def rejections_of(items):
    return [i for i in items if isinstance(i, Rejection)]


def test_array_of_objects(fixtures):
    items = list(iter_json(fixtures / "valid.json"))
    assert [i.data["transactionId"] for i in items] == ["TX-4001", "TX-4002", "TX-4003"]
    assert items[0].location == "record 1"


def test_json_lines(fixtures):
    items = list(iter_json(fixtures / "valid.jsonl"))
    assert [i.data["transaction_id"] for i in items] == ["TX-5001", "TX-5002", "TX-5003"]


def test_fineract_page_wrapper_is_unwrapped(fixtures):
    items = list(iter_json(fixtures / "fineract_page.json"))
    assert [i.data["transactionId"] for i in items] == ["FIN-1", "FIN-2"]


def test_corrupted_array_keeps_good_records_and_reports_bad_ones(fixtures):
    items = list(iter_json(fixtures / "corrupted.json"))
    assert [r.data.get("transactionId") for r in records_of(items)] == ["TX-6001", None, "TX-6002"]
    reasons = [r.reason for r in rejections_of(items)]
    assert reasons[0] == "record is not a JSON object (got int)"
    assert reasons[1].startswith("malformed JSON")
    assert rejections_of(items)[1].location == "record 5"


@pytest.mark.parametrize(
    ("content", "count"),
    [("", 0), ("   \n", 0), ("[]", 0), ("[ ]", 0)],
)
def test_empty_documents(write_file, content, count):
    assert len(list(iter_json(write_file("e.json", content)))) == count


def test_single_object_is_one_record(write_file):
    items = list(iter_json(write_file("one.json", '{"transactionId": "T1", "date": "2026-01-01"}')))
    assert items == [RawRecord("record 1", {"transactionId": "T1", "date": "2026-01-01"})]


def test_wrapper_with_a_single_unnamed_list(write_file):
    path = write_file("w.json", '{"meta": {"n": 1}, "rows": [{"transactionId": "T1"}]}')
    assert [i.data for i in iter_json(path)] == [{"transactionId": "T1"}]


def test_missing_comma_between_records(write_file):
    items = list(iter_json(write_file("bad.json", '[{"a": 1} {"b": 2}]')))
    assert isinstance(items[0], RawRecord)
    assert "expected ','" in items[1].reason


def test_malformed_json_lines(write_file):
    items = list(iter_json(write_file("bad.jsonl", '{"a": 1}\n{"b": \n')))
    assert isinstance(items[0], RawRecord)
    assert items[1].reason.startswith("malformed JSON")


def test_scalar_top_level_value_is_rejected(write_file):
    items = list(iter_json(write_file("n.json", "12345")))
    assert items == [Rejection("record 1", "record is not a JSON object (got int)")]


def test_records_split_across_read_chunks(write_file, monkeypatch):
    monkeypatch.setattr(json_parser, "CHUNK_SIZE", 7)
    content = "[" + ",".join(f'{{"transactionId": "T{i}", "n": {i * 1000}}}' for i in range(50))
    path = write_file("chunks.json", content + "]")
    items = list(iter_json(path))
    assert len(items) == 50
    assert items[-1].data == {"transactionId": "T49", "n": 49000}


def test_numbers_cut_at_a_chunk_edge_are_read_whole(write_file, monkeypatch):
    monkeypatch.setattr(json_parser, "CHUNK_SIZE", 3)
    items = list(iter_json(write_file("num.jsonl", "123456\n")))
    assert items == [Rejection("record 1", "record is not a JSON object (got int)")]


def test_invalid_utf8(write_file):
    with pytest.raises(IngestError, match="UTF-8"):
        list(iter_json(write_file("bad.json", b'[{"a": "\xff"}]')))


def test_missing_file(tmp_path):
    with pytest.raises(IngestError, match="cannot open"):
        list(iter_json(tmp_path / "missing.json"))
