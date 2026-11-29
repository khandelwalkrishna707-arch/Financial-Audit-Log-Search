"""End-to-end: run the real CLI as a subprocess on a 10,000-row dataset."""

import csv
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from audit_search.search.queries import build_criteria, search
from audit_search.storage.database import connect

ROWS = 10_000
SRC = Path(__file__).resolve().parents[2] / "src"


def cli(*args, cwd):
    env = dict(os.environ, PYTHONPATH=str(SRC))
    return subprocess.run([sys.executable, "-m", "audit_search", *args], cwd=cwd, env=env,
                          capture_output=True, text=True, timeout=120)


@pytest.fixture(scope="module")
def dataset(tmp_path_factory, gen):
    folder = tmp_path_factory.mktemp("e2e")
    truth = gen.generate_records(ROWS, seed=42)
    gen.write_csv_log(truth, folder / "audit.csv", seed=42, corrupt=4)
    started = time.perf_counter()
    result = cli("--db", "audit.db", "import", "--file", "audit.csv", cwd=folder)
    elapsed = time.perf_counter() - started
    assert result.returncode == 0, result.stderr
    return folder, truth, result.stdout, elapsed


def test_import_10k_rows_under_3_seconds(dataset):
    _, _, out, elapsed = dataset
    assert "new records       10000" in out and "rejected                4" in out
    assert elapsed < 3.0, f"import took {elapsed:.2f}s (process start-up included)"


def test_find_by_id(dataset):
    folder, truth, _, _ = dataset
    target = truth[1234]
    result = cli("--db", "audit.db", "find", "--id", target.transaction_id, cwd=folder)
    assert result.returncode == 0
    assert target.transaction_id in result.stdout and target.event_date in result.stdout
    assert "1 record found" in result.stdout


def test_range_export_matches_truth(dataset):
    folder, truth, _, _ = dataset
    result = cli("--db", "audit.db", "range", "--from", "2026-01-01", "--to", "2026-03-31",
                 "--export", "q1_report.csv", cwd=folder)
    assert result.returncode == 0, result.stderr
    expected = sorted(
        (r.event_date, r.transaction_id) for r in truth if r.event_date[:10] <= "2026-03-31"
    )
    with (folder / "q1_report.csv").open(newline="") as fh:
        rows = [(r["event_date"], r["transaction_id"]) for r in csv.DictReader(fh)]
    assert rows == expected


def test_indexed_queries_under_50_ms(dataset):
    folder, truth, _, _ = dataset
    conn = connect(folder / "audit.db")
    queries = [
        build_criteria(transaction_id=truth[5000].transaction_id),
        build_criteria(transaction_id="TX-5", prefix=True),
        build_criteria(date_from="2026-06-01", date_to="2026-06-30"),
        build_criteria(date_from="2026-01-01", date_to="2026-12-31", action_type="FEE"),
    ]
    for criteria in queries:
        search(conn, criteria)  # warm the page cache
        started = time.perf_counter()
        search(conn, criteria)
        elapsed_ms = (time.perf_counter() - started) * 1000
        assert elapsed_ms < 50, f"{criteria} took {elapsed_ms:.1f} ms"
    conn.close()


def test_errors_use_exit_code_1_and_stderr(dataset):
    folder, _, _, _ = dataset
    result = cli("--db", "audit.db", "import", "--file", "missing.csv", cwd=folder)
    assert result.returncode == 1 and "file not found" in result.stderr
    assert cli("find", cwd=folder).returncode == 2
