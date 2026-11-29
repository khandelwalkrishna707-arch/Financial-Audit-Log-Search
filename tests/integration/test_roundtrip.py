"""Import -> query -> export, checked against the generator's ground truth."""

import csv
import random
from pathlib import Path

import pytest

from audit_search.export.csv_writer import write_csv
from audit_search.importer import import_file, import_paths
from audit_search.search.queries import build_criteria, find_by_id, find_in_range, search

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples"


def check_matches_truth(rows, truth, source_file):
    by_id = {r.transaction_id: r for r in truth}
    assert len(rows) == len(truth)
    for row in rows:
        expected = by_id[row["transaction_id"]]
        assert row["event_date"] == expected.event_date
        assert row["account_id"] == expected.account_id
        assert row["action_type"] == expected.action_type
        assert float(row["amount"]) == expected.amount
        assert row["user_id"] == expected.user_id
        assert row["source_file"] == source_file


@pytest.mark.parametrize("fmt", ["csv", "json", "jsonl"])
def test_every_exported_row_matches_the_source(conn, gen, tmp_path, fmt):
    truth = gen.generate_records(500, seed=99)
    log = tmp_path / f"log.{fmt}"
    if fmt == "csv":
        gen.write_csv_log(truth, log, seed=5)
    else:
        gen.write_json_log(truth, log, seed=5, lines=fmt == "jsonl")
    summary = import_file(conn, log)
    assert (summary.inserted, summary.rejected, summary.duplicates) == (500, 0, 0)

    out = tmp_path / "export.csv"
    assert write_csv(search(conn, build_criteria()), out) == 500
    with out.open(newline="", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        header = next(reader)
        rows = [dict(zip(header, r, strict=True)) for r in reader]
    check_matches_truth(rows, truth, log.name)


def test_precision_and_recall_are_100_percent(conn, gen, tmp_path):
    truth = gen.generate_records(2000, seed=3)
    log = tmp_path / "log.csv"
    gen.write_csv_log(truth, log, seed=3)
    import_file(conn, log)
    rng = random.Random(1)

    for record in rng.sample(truth, 200):
        (found,) = find_by_id(conn, record.transaction_id)
        assert found.event_date == record.event_date

    for prefix in ("TX-1", "TX-55", "TX-98721", "TX-0", "ZZ"):
        expected = {r.transaction_id for r in truth if r.transaction_id.startswith(prefix)}
        got = {r.transaction_id for r in find_by_id(conn, prefix, prefix=True)}
        assert got == expected

    for _ in range(30):
        a, b = sorted(rng.sample(truth, 2), key=lambda r: r.moment)
        start, end = a.event_date, b.event_date
        expected = {r.transaction_id for r in truth if start <= r.event_date <= end}
        results = find_in_range(conn, start, end)
        assert {r.transaction_id for r in results} == expected
        dates = [r.event_date for r in results]
        assert dates == sorted(dates)

    for month in range(1, 13):
        start, end = f"2026-{month:02d}-01", f"2026-{month:02d}-28"
        expected = {r.transaction_id for r in truth if start <= r.event_date[:10] <= end}
        assert {r.transaction_id for r in find_in_range(conn, start, end)} == expected


def test_committed_samples_import_as_documented(conn):
    summaries = import_paths(conn, [SAMPLES])
    assert [s.source_file for s in summaries] == ["audit-2026.csv", "audit-2026.json"]
    csv_run, json_run = summaries
    assert (csv_run.inserted, csv_run.rejected) == (400, 3)
    assert (json_run.inserted, json_run.duplicates, json_run.rejected) == (200, 100, 2)
    (known,) = find_by_id(conn, "TX-98721")
    assert known.event_date == "2026-02-14T11:20:00Z" and known.action_type == "DISBURSEMENT"


def test_samples_are_reproducible(gen, tmp_path):
    gen.make_samples(tmp_path)
    for name in ("audit-2026.csv", "audit-2026.json"):
        assert (tmp_path / name).read_bytes() == (SAMPLES / name).read_bytes(), name


def test_overlapping_exports_with_update_policy(conn, gen, tmp_path):
    truth = gen.generate_records(300, seed=8)
    gen.write_csv_log(truth[:200], tmp_path / "a.csv", seed=1)
    gen.write_json_log(truth[100:], tmp_path / "b.json", seed=2)
    import_file(conn, tmp_path / "a.csv")
    second = import_file(conn, tmp_path / "b.json", "update")
    assert (second.inserted, second.duplicates, second.updated) == (100, 100, 0)
    assert len(search(conn, build_criteria())) == 300
