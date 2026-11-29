# Contributing

Thanks for helping improve Financial Audit Log Search. This project follows a
simple issue → branch → pull request workflow, and CI must pass before merging.

## Set up

```bash
git clone https://github.com/khandelwalkrishna707-arch/Financial-Audit-Log-Search.git
cd Financial-Audit-Log-Search
python3 -m venv .venv && source .venv/bin/activate
pip install -e . -r requirements-dev.txt
pytest
```

## Workflow

1. **Open an issue** for each feature or bug. Use the W1–W4 milestones.
2. **Branch from `main`** and name the branch after the issue:
   `feature/date-normalizer` or `fix/csv-quoting`.
3. **Write code and tests together.** Commit small, focused changes.
4. **Push and open a pull request** that links the issue (`Fixes #12`).
5. **CI runs** lint, the tests with coverage (at least 85%) and the performance
   benchmark. A mentor reviews the diff.
6. **Address review comments** with new commits. Then merge into `main` and
   delete the branch.
7. **Pull `main`** before starting the next task.

## Commit messages

Use [Conventional Commits](https://www.conventionalcommits.org/) with the layer
as the scope:

```
feat(ingest): stream JSON Lines files
fix(normalize): reject month-first dates instead of guessing
docs: document the duplicate policy
test(search): cover prefix lookups with wildcard characters
```

## Rules the review checks

* **SQL:** values are always bound with `?`. Never build SQL with f-strings,
  `%` or `.format()`. `tests/unit/test_sql_safety.py` fails the build if you do.
* **Layers:** each module talks only to the layer next to it (see
  `docs/architecture.md`). Shared types go in `models.py` and errors in
  `errors.py`.
* **Malformed input:** a bad row must become a `Rejection` with a readable
  reason, never an exception that stops the import.
* **Privacy:** never commit real audit logs or databases. Use
  `scripts/generate_synthetic_data.py` for test data and bug reports.
* **Style:** `ruff check .` must pass. Code must support Python 3.10+, so do not
  use `datetime.UTC`, `typing.Self` or `StrEnum`.
* **Tests:** every change comes with tests. Put pure functions in
  `tests/unit/`, import → query → export flows in `tests/integration/`, and
  CLI subprocess runs in `tests/e2e/`.
