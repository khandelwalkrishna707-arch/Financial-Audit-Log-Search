# Financial Audit Log Search

An offline Python command-line tool for exported financial audit logs. It
imports CSV or JSON logs, such as the audit trails exported by Apache Fineract
and the Mifos Initiative, and indexes them in a local SQLite file. Reviewers can
then search by **transaction ID** (exact or prefix) or **date range** and export
the results to CSV.

*Project G395, Open Source Developer OJT (4-week track).*

* **Fast:** 10,000 records import in well under a second, and indexed searches
  return in a few milliseconds.
* **Consistent:** every date is stored as ISO 8601 UTC (`2026-03-14T09:30:00Z`),
  whatever format or timezone the source used.
* **Safe:** it runs fully offline, uses only parameterised SQL, never crashes on
  malformed rows, and counts and controls duplicates.
* **Light:** it needs only Python 3.10+ and the standard library. Flask is
  needed only for the optional localhost dashboard.

> **Scope:** the tool indexes and retrieves the records it is given. It does not
> validate financial correctness, reconcile ledgers or replace an official audit
> sign-off.

## Quick start (under 2 minutes)

```bash
git clone https://github.com/khandelwalkrishna707-arch/Financial-Audit-Log-Search.git
cd Financial-Audit-Log-Search
python3 -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e .

audit-search import --file data/samples/audit-2026.csv --on-duplicate skip
audit-search find --id TX-98721
```

```
TRANSACTION ID  EVENT DATE (UTC)      ACCOUNT   ACTION          AMOUNT  USER
--------------  --------------------  --------  ------------  --------  -------
TX-98721        2026-02-14T11:20:00Z  ACC-1042  DISBURSEMENT  25000.00  user-03
1 record found in 0.0 ms
```

You can also run it as `python -m audit_search …`.

### Install a release without cloning

Each [GitHub Release](https://github.com/khandelwalkrishna707-arch/Financial-Audit-Log-Search/releases)
has a ready-to-install package attached:

```bash
pip install https://github.com/khandelwalkrishna707-arch/Financial-Audit-Log-Search/releases/download/v1.0.1/audit_log_search-1.0.1-py3-none-any.whl
audit-search --help
```

Releases are published automatically. Pushing a version tag (for example
`git tag v1.0.1 && git push origin v1.0.1`) runs the tests, builds the package
and creates the Release, using the notes from [CHANGELOG.md](CHANGELOG.md).

## Commands

| Command | What it does |
|---|---|
| `import --file PATH` / `--dir DIR` | Import one or more CSV/JSON files, or every log in a folder |
| `find --id ID` / `find --prefix TEXT` | Exact or prefix transaction ID lookup |
| `range --from DATE --to DATE` | Inclusive date-range search, sorted by event time |
| `export --out FILE [criteria]` | Write any search, or the whole database, to CSV |
| `stats` | Record counts, date span, actions and recent imports |
| `menu` | Interactive terminal menu |
| `web` | Optional dashboard on `http://127.0.0.1:5000` |

```bash
audit-search import --file data/samples/audit-2026.csv --on-duplicate skip
audit-search import --dir data/samples                       # batch import a folder
audit-search find --id TX-98721
audit-search find --prefix TX-987
audit-search range --from 2026-01-01 --to 2026-03-31
audit-search range --from 2026-01-01 --to 2026-03-31 --export q1_report.csv
audit-search range --from 2026-01-01 --to 2026-03-31 --action DISBURSEMENT --min-amount 10000
audit-search export --out exports/user-03.csv --user user-03
audit-search menu
```

**Global option:** `--db PATH` chooses the SQLite file. The default is
`audit.db` in the current folder, or the path in `$AUDIT_SEARCH_DB`.

**Search filters** (for `find`, `range` and `export`): `--account`, `--user`,
`--action`, `--min-amount`, `--max-amount` and `--limit`.

**Export options:** `--force` overwrites an existing file. Without it, an
existing file is never replaced. `--excel-safe` stops spreadsheet apps from
running formula-like text such as `=…` or `@…` as formulas.

**Import options:** `--on-duplicate skip|update`, `--format auto|csv|json`,
`--assume-tz TZ` for timestamps that have no offset, and `--show-rejects N`.

**Exit codes:** `0` success, `1` error (with the message on stderr), `2` bad
usage.

## What an import reports

```
Imported audit-2026.json (json)
  rows read             302
  accepted              300
    new records         200
    duplicates          100   (policy: skip, kept existing)
  rejected                2
  time                 0.01 s
  rejected rows:
    record 154: missing transaction ID
    record 286: unrecognised date format: 'yesterday'
```

The two sample files overlap by 100 transactions on purpose, and they write the
same events in different date formats. The duplicates are still detected.

## Input files

* **CSV:** comma, semicolon, tab or pipe delimited, with an optional UTF-8 BOM.
  The first line must be a header.
* **JSON:** an array of objects, JSON Lines (`.jsonl`/`.ndjson`), or a wrapper
  object such as Fineract's `{"pageItems": [...]}`. Arrays and JSON Lines are
  streamed, so large files never load into memory at once.
* **Column names** are matched flexibly. `transaction_id`, `Transaction ID`,
  `transactionId` and `txn_id` are all the transaction ID, and `date`,
  `timestamp`, `madeOnDate` and `created_at` are all the event date. See
  `FIELD_ALIASES` in [`ingest/validator.py`](src/audit_search/ingest/validator.py).
* **Required fields:** transaction ID and date. Rows without them are rejected
  and listed with the reason. All other fields are optional.
* **Malformed rows** are rejected with the reason and never crash the import.
  Examples: wrong column count, impossible date, non-numeric amount.
* **Amounts** can be `1250.50`, `1,250.50`, `$1,250.50` or `(75.00)` (which
  means a negative amount). Anything else is rejected rather than stored as 0.

## Date rules

Every date is stored as ISO 8601 UTC. Accepted inputs include ISO 8601 with
`Z` or an offset, `YYYY-MM-DD HH:MM[:SS]`, day-first `DD/MM/YYYY`, month names,
Unix epoch seconds or milliseconds, and Fineract date arrays. Values with no
offset are read as UTC unless you pass `--assume-tz`. Ranges are inclusive, and
a date-only `--to` covers the whole day. Month-first dates (`03/14/2026`) are
not accepted. Full list: [docs/date_formats.md](docs/date_formats.md).

## Duplicate rules

A record is a duplicate when another record has the same **transaction ID and
event date**. Every duplicate is counted.

* `--on-duplicate skip` (the default) keeps the stored record, so re-importing
  the same file is harmless.
* `--on-duplicate update` replaces the stored account, action, amount and user
  with the new values. Only rows that actually change are counted as updated.

Each record also keeps its provenance: source file, the file's SHA-256 and the
import time. Re-importing an identical file prints a note saying when it was
first imported.

## Web dashboard (optional)

```bash
pip install -e ".[web]"
audit-search web            # http://127.0.0.1:5000
```

The dashboard reuses the same search and export code as the CLI. It only ever
binds to `127.0.0.1`, refuses requests for any other host name, and loads no
external resources. See [docs/data_privacy.md](docs/data_privacy.md).

## Development

```bash
pip install -e . -r requirements-dev.txt
pytest --cov                                   # 300+ tests, coverage target 85%
ruff check .
python scripts/benchmark.py --check            # import and query time targets
python scripts/generate_synthetic_data.py --rows 10000 --out big.csv
python scripts/generate_synthetic_data.py --samples data/samples   # rebuild the samples
```

| Target | Result on a laptop (`scripts/benchmark.py`) |
|---|---|
| Import 10,000 records in under 3.0 s | about 0.2 s |
| Indexed queries in under 50 ms on 10,000 records | under 4 ms (p95) |
| Zero unparameterised SQL | enforced by `tests/unit/test_sql_safety.py` |
| 85% test coverage | about 99%, enforced in CI |

CI (GitHub Actions) runs lint, tests with coverage, and the benchmark on
Python 3.10–3.13 for every push and pull request.

## Project layout

```
src/audit_search/
  cli.py, menu.py, __main__.py   entry points
  importer.py                    import pipeline (ingest -> normalize -> storage)
  models.py, errors.py, config.py
  ingest/      csv_parser.py, json_parser.py, validator.py
  normalize/   dates.py, fields.py
  storage/     schema.sql, database.py, duplicates.py
  search/      queries.py
  export/      formatter.py, csv_writer.py
  web/         app.py, templates/, static/      (optional Flask dashboard)
tests/         unit/, integration/, e2e/, fixtures/
data/samples/  synthetic audit logs (never real data)
scripts/       generate_synthetic_data.py, benchmark.py
docs/          architecture.md, date_formats.md, data_privacy.md
```

Design details: [docs/architecture.md](docs/architecture.md). How to
contribute: [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Released under the [MIT License](LICENSE). Copyright (c) 2026 Krishna Khandelwal.
