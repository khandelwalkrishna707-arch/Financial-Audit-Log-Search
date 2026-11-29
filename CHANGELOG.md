# Changelog

All notable changes to this project are listed here. Versions follow
[Semantic Versioning](https://semver.org/).

## [1.0.1] - 2026-11-29

### Added

- MIT License. The `LICENSE` file is now included in the package and declared
  in its metadata.

## [1.0.0] - 2026-11-29

First complete release of the Financial Audit Log Search tool. It implements
the technical design document for Project G395.

### Added

- Import CSV and JSON audit logs: JSON arrays, JSON Lines and Fineract
  `pageItems` wrappers. Files are streamed row by row, and malformed rows are
  rejected with a reason instead of stopping the import.
- Date normalisation to ISO 8601 UTC from ISO 8601, day-first, month-name,
  RFC 2822, Unix epoch and Fineract array formats, with `--assume-tz` for
  timestamps that have no offset.
- Indexed SQLite storage with 1,000-row batches and parameterised SQL only.
- A duplicate policy (`skip` or `update`) with counts in every import summary.
- Transaction ID lookup (exact and prefix) and inclusive date-range search,
  sorted by event time.
- Filters by account, user, action type and amount range.
- CSV export with stable headers, safe quoting, atomic writes, overwrite
  protection and an optional `--excel-safe` mode.
- The `audit-search` CLI (`import`, `find`, `range`, `export`, `stats`, `menu`,
  `web`) and an interactive terminal menu.
- An optional Flask dashboard that only listens on `127.0.0.1:5000`.
- Import provenance (source file, SHA-256, import time) and folder import.
- 300+ automated tests at about 99% coverage, a benchmark script, and a
  synthetic data generator.

### Performance (10,000 records)

- Import: about 0.2 s (target under 3.0 s).
- Indexed queries: under 4 ms p95 (target under 50 ms).

[1.0.1]: https://github.com/khandelwalkrishna707-arch/Financial-Audit-Log-Search/releases/tag/v1.0.1
[1.0.0]: https://github.com/khandelwalkrishna707-arch/Financial-Audit-Log-Search/releases/tag/v1.0.0
