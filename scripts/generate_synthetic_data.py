#!/usr/bin/env python3
"""Generate synthetic, sanitised audit logs for demos, tests and benchmarks.

No real customer data is used: IDs, accounts, users and amounts are random but
reproducible (fixed seed). Dates are written in a mix of formats on purpose, so
imports exercise the date normaliser.

Examples:
    python scripts/generate_synthetic_data.py --rows 10000 --out big.csv
    python scripts/generate_synthetic_data.py --rows 500 --format json --out logs.json
    python scripts/generate_synthetic_data.py --samples data/samples   # rebuild demo files
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

UTC = timezone.utc
ACTIONS = ("DEPOSIT", "WITHDRAWAL", "DISBURSEMENT", "REPAYMENT", "TRANSFER", "FEE", "REVERSAL")
ACTION_WEIGHTS = (30, 22, 8, 20, 12, 5, 3)
CSV_HEADER = ("transaction_id", "event_date", "account_id", "action_type", "amount", "user_id")
CSV_DATE_STYLES = ("iso_z", "iso_offset", "space_naive", "day_first", "iso_millis")
JSON_DATE_STYLES = ("iso_z", "iso_offset", "epoch_ms", "fineract_array")
OFFSETS = (timedelta(hours=5, minutes=30), timedelta(hours=-4), timedelta(hours=1))
#: Always present so the README examples (find --id TX-98721) work on the samples.
KNOWN_RECORD_ID = "TX-98721"


@dataclass(frozen=True)
class Record:
    """Ground truth for one synthetic event (what a correct import must store)."""

    transaction_id: str
    moment: datetime  # UTC, whole seconds
    account_id: str
    action_type: str
    amount: float
    user_id: str

    @property
    def event_date(self) -> str:
        return self.moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def generate_records(count: int, seed: int = 2026, year: int = 2026) -> list[Record]:
    """Return ``count`` records with unique transaction IDs, sorted by time."""
    rng = random.Random(seed)
    id_space = range(10000, 10000 + max(90000, count * 3))
    numbers = [n for n in rng.sample(id_space, count + 1) if n != 98721][: max(count - 1, 0)]
    start = datetime(year, 1, 1, tzinfo=UTC)
    seconds_in_year = int((datetime(year + 1, 1, 1, tzinfo=UTC) - start).total_seconds())
    records = []
    if count > 0:
        records.append(
            Record(KNOWN_RECORD_ID, datetime(year, 2, 14, 11, 20, 0, tzinfo=UTC), "ACC-1042",
                   "DISBURSEMENT", 25000.0, "user-03")
        )
    for number in numbers:
        action = rng.choices(ACTIONS, ACTION_WEIGHTS)[0]
        if action == "DISBURSEMENT":
            amount = rng.uniform(1000, 50000)
        elif action == "FEE":
            amount = rng.uniform(1, 50)
        else:
            amount = rng.uniform(10, 5000)
        if action == "REVERSAL":
            amount = -amount
        records.append(
            Record(
                transaction_id=f"TX-{number:05d}",
                moment=start + timedelta(seconds=rng.randrange(seconds_in_year)),
                account_id=f"ACC-{rng.randint(1001, 1080)}",
                action_type=action,
                amount=round(amount, 2),
                user_id=f"user-{rng.randint(1, 12):02d}",
            )
        )
    records.sort(key=lambda r: (r.moment, r.transaction_id))
    return records


def render_date(moment: datetime, style: str, rng: random.Random) -> Any:
    """Write a UTC moment in one of the supported source formats."""
    if style == "iso_z":
        return moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    if style == "iso_millis":
        return moment.strftime("%Y-%m-%dT%H:%M:%S") + f".{rng.randrange(1000):03d}Z"
    if style == "iso_offset":
        offset = rng.choice(OFFSETS)
        local = moment.astimezone(timezone(offset))
        return local.isoformat()
    if style == "space_naive":
        return moment.strftime("%Y-%m-%d %H:%M:%S")
    if style == "day_first":
        return moment.strftime("%d/%m/%Y %H:%M:%S")
    if style == "epoch_ms":
        return int(moment.timestamp()) * 1000
    if style == "fineract_array":
        return [moment.year, moment.month, moment.day, moment.hour, moment.minute, moment.second]
    raise ValueError(f"unknown date style {style!r}")


def _render_amount(amount: float, rng: random.Random) -> str:
    if abs(amount) >= 1000 and rng.random() < 0.3:
        return f"{amount:,.2f}"  # thousands separators, e.g. "12,500.00"
    return f"{amount:.2f}"


def write_csv_log(records: list[Record], path: Path, seed: int = 1, corrupt: int = 0) -> None:
    rng = random.Random(seed)
    rows: list[list[str]] = []
    for r in records:
        rows.append([
            r.transaction_id,
            str(render_date(r.moment, rng.choice(CSV_DATE_STYLES), rng)),
            r.account_id,
            r.action_type.title() if rng.random() < 0.2 else r.action_type,
            _render_amount(r.amount, rng),
            r.user_id,
        ])
    bad_rows = [
        ["", "2026-05-01T10:00:00Z", "ACC-1001", "DEPOSIT", "10.00", "user-01"],  # no ID
        ["TX-BAD-DATE", "31/02/2026", "ACC-1001", "DEPOSIT", "10.00", "user-01"],  # bad date
        ["TX-BAD-ROW", "2026-05-01"],  # wrong column count
        ["TX-BAD-AMOUNT", "2026-05-02T08:00:00Z", "ACC-1002", "FEE", "ten", "user-02"],
    ]
    for i in range(corrupt):
        rows.insert(rng.randrange(len(rows) + 1), bad_rows[i % len(bad_rows)])
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(CSV_HEADER)
        writer.writerows(rows)


def write_json_log(
    records: list[Record], path: Path, seed: int = 2, corrupt: int = 0, lines: bool = False
) -> None:
    """Fineract-style keys (transactionId, date, accountNo, transactionType, maker)."""
    rng = random.Random(seed)
    items: list[Any] = []
    for r in records:
        action: Any = r.action_type
        if rng.random() < 0.3:  # Fineract nests enum values
            action = {"id": ACTIONS.index(r.action_type) + 1,
                      "code": f"transactionType.{r.action_type.lower()}",
                      "value": r.action_type.title()}
        items.append({
            "transactionId": r.transaction_id,
            "date": render_date(r.moment, rng.choice(JSON_DATE_STYLES), rng),
            "accountNo": r.account_id,
            "transactionType": action,
            "amount": r.amount,
            "maker": r.user_id,
        })
    bad_items: list[Any] = [
        {"date": "2026-06-01T00:00:00Z", "amount": 5},  # no ID
        {"transactionId": "TX-BAD-JSON-DATE", "date": "yesterday"},
        "not an object",
    ]
    for i in range(corrupt):
        items.insert(rng.randrange(len(items) + 1), bad_items[i % len(bad_items)])
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        if lines:
            for item in items:
                fh.write(json.dumps(item) + "\n")
        else:
            json.dump(items, fh, indent=1)
            fh.write("\n")


def make_samples(out_dir: Path) -> None:
    """Rebuild the committed demo files: 400 CSV rows and 300 JSON rows, 100 shared."""
    records = generate_records(600, seed=2026)
    write_csv_log(records[:400], out_dir / "audit-2026.csv", seed=11, corrupt=3)
    write_json_log(records[300:], out_dir / "audit-2026.json", seed=12, corrupt=2)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rows", type=int, default=1000, help="number of records")
    parser.add_argument("--seed", type=int, default=2026, help="random seed (reproducible)")
    parser.add_argument("--format", choices=["csv", "json", "jsonl"], default="csv")
    parser.add_argument("--corrupt", type=int, default=0, help="add N malformed rows")
    parser.add_argument("--out", type=Path, help="output file")
    parser.add_argument("--samples", type=Path, metavar="DIR",
                        help="rebuild the demo sample files in DIR instead")
    args = parser.parse_args(argv)

    if args.samples:
        make_samples(args.samples)
        print(f"Sample files written to {args.samples}")
        return 0
    if args.out is None:
        parser.error("--out is required unless --samples is given")
    records = generate_records(args.rows, seed=args.seed)
    if args.format == "csv":
        write_csv_log(records, args.out, seed=args.seed, corrupt=args.corrupt)
    else:
        write_json_log(records, args.out, seed=args.seed, corrupt=args.corrupt,
                       lines=args.format == "jsonl")
    print(f"Wrote {len(records)} records (+{args.corrupt} malformed) to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
