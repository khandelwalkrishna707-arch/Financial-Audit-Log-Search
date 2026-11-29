#!/usr/bin/env python3
"""Measure import time and query latency against the project targets.

Targets (from the design document):
    * import 10,000 records in under 3.0 seconds
    * indexed queries return in under 50 ms on a 10,000-record database

Usage:
    python scripts/benchmark.py              # 10,000 rows, print a report
    python scripts/benchmark.py --check      # exit 1 if a target is missed (for CI)
"""

from __future__ import annotations

import argparse
import statistics
import sys
import tempfile
import time
from pathlib import Path

from generate_synthetic_data import generate_records, write_csv_log

from audit_search.importer import import_file
from audit_search.search.queries import build_criteria, search
from audit_search.storage.database import connect

IMPORT_TARGET_S = 3.0
QUERY_TARGET_MS = 50.0


def _time_query(conn, criteria, repeats: int) -> tuple[float, float, int]:
    samples = []
    count = 0
    for _ in range(repeats):
        started = time.perf_counter()
        count = len(search(conn, criteria))
        samples.append((time.perf_counter() - started) * 1000)
    samples.sort()
    p95 = samples[max(0, int(len(samples) * 0.95) - 1)]
    return statistics.median(samples), p95, count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rows", type=int, default=10_000)
    parser.add_argument("--repeats", type=int, default=50)
    parser.add_argument("--check", action="store_true", help="exit 1 if a target is missed")
    args = parser.parse_args(argv)

    records = generate_records(args.rows, seed=7)
    with tempfile.TemporaryDirectory() as tmp:
        log = Path(tmp) / "bench.csv"
        write_csv_log(records, log, seed=7)
        conn = connect(Path(tmp) / "bench.db")

        summary = import_file(conn, log)
        import_ok = summary.elapsed_seconds < IMPORT_TARGET_S
        print(f"Import   {summary.inserted:>6} rows   {summary.elapsed_seconds:7.3f} s   "
              f"target < {IMPORT_TARGET_S:.1f} s   {'PASS' if import_ok else 'FAIL'}")

        sample = records[len(records) // 2]
        queries = {
            "exact ID": build_criteria(transaction_id=sample.transaction_id),
            "ID prefix": build_criteria(transaction_id=sample.transaction_id[:5], prefix=True),
            "date range (1 month)": build_criteria(date_from="2026-03-01", date_to="2026-03-31"),
            "range + action filter": build_criteria(
                date_from="2026-01-01", date_to="2026-06-30", action_type="DEPOSIT"
            ),
        }
        all_ok = import_ok
        for name, criteria in queries.items():
            median, p95, count = _time_query(conn, criteria, args.repeats)
            ok = p95 < QUERY_TARGET_MS
            all_ok &= ok
            print(f"{name:<22} {count:>6} rows   median {median:6.2f} ms   p95 {p95:6.2f} ms   "
                  f"target < {QUERY_TARGET_MS:.0f} ms   {'PASS' if ok else 'FAIL'}")
        conn.close()

    if args.check and not all_ok:
        print("One or more targets were missed.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
