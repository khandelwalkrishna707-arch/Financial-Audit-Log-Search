# Data privacy guide

Audit logs contain account numbers, amounts and staff IDs. This tool is built
so that this data never leaves the reviewer's machine.

## What the tool does

* **Offline only.** The CLI makes no network calls. It needs no account, API key
  or cloud database.
* **One local file.** Everything is stored in a single SQLite file (`audit.db` by
  default, or `--db PATH` / `$AUDIT_SEARCH_DB`). Deleting that file deletes the
  index.
* **Localhost-only dashboard.** `audit-search web` binds to `127.0.0.1:5000` and
  cannot be configured to listen on other interfaces. Requests whose `Host`
  header is not `127.0.0.1` or `localhost` are refused, which blocks
  DNS-rebinding attacks from web pages open in the same browser. Pages use a
  strict Content-Security-Policy, load no external scripts, fonts or CDNs, and
  are sent with `Cache-Control: no-store`.
* **No code execution from data.** Values are only ever passed to SQLite as
  bound parameters, inserted into web pages as text (never HTML), and control
  characters are made visible before printing to the terminal.
* **Exports stay where you put them.** CSV exports are written to the path you
  give. An existing file is never overwritten without `--force`.

## What reviewers should do

1. **Never commit real logs or databases.** `.gitignore` excludes `*.db`,
   `*.sqlite3`, `exports/` and `*.log`. Only the synthetic files in
   `data/samples/` belong in Git.
2. **Use synthetic data for bug reports.** Reproduce problems with
   `scripts/generate_synthetic_data.py` instead of attaching client files to
   issues or pull requests.
3. **Keep the database on an encrypted disk** (FileVault, BitLocker, LUKS) and
   delete `audit.db` and exports when the review is finished.
4. **Opening exports in a spreadsheet?** Use `--excel-safe`. It prefixes text
   cells that start with `=`, `+`, `-` or `@` with `'` so that a malicious value in
   a log cannot run as a spreadsheet formula. It is off by default so that
   exports match the source exactly.

## Scope

The tool indexes and retrieves the records it is given. It does not validate
financial correctness, reconcile ledgers or replace an official audit sign-off.
