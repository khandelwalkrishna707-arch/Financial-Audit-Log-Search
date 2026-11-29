import pytest

from audit_search import config
from audit_search.errors import AuditSearchError, IngestError
from audit_search.importer import file_sha256, import_file, import_paths
from audit_search.normalize.dates import parse_timezone
from audit_search.search.queries import build_criteria as crit
from audit_search.search.queries import find_by_id, search


def test_valid_csv_summary(conn, fixtures):
    summary = import_file(conn, fixtures / "valid.csv")
    assert (summary.read, summary.inserted, summary.duplicates, summary.rejected) == (5, 5, 0, 0)
    assert summary.file_format == "csv" and summary.policy == "skip"
    assert summary.file_hash == file_sha256(fixtures / "valid.csv")
    (record,) = find_by_id(conn, "TX-2001")
    assert record.event_date == "2026-02-10T06:30:00Z"
    assert record.source_file == "valid.csv" and record.imported_at.endswith("Z")


def test_corrupted_csv_is_imported_without_crashing(conn, fixtures):
    summary = import_file(conn, fixtures / "corrupted.csv")
    assert summary.read == 8 and summary.inserted == 2 and summary.rejected == 6
    reasons = {r.location: r.reason for r in summary.rejections}
    assert reasons == {
        "line 3": "missing transaction ID",
        "line 4": "missing date",
        "line 5": "unrecognised date format: 'not a date'",
        "line 6": "malformed row: expected 6 columns, found 2",
        "line 7": "invalid amount: 'ten dollars'",
        "line 8": "malformed row: expected 6 columns, found 7",
    }


def test_json_and_jsonl_and_wrapper(conn, fixtures):
    assert import_file(conn, fixtures / "valid.json").inserted == 3
    assert import_file(conn, fixtures / "valid.jsonl").inserted == 3
    assert import_file(conn, fixtures / "fineract_page.json").inserted == 2
    (deposit,) = find_by_id(conn, "TX-4001")
    assert deposit.action_type == "DEPOSIT" and deposit.user_id == "mifos"
    (by_epoch,) = find_by_id(conn, "TX-4003")
    assert by_epoch.event_date == "2026-05-02T09:00:00Z" and by_epoch.account_id == "8"
    (fin,) = find_by_id(conn, "FIN-2")
    assert fin.event_date == "2026-07-02T11:00:00Z" and fin.action_type == "APPROVE"


def test_corrupted_json(conn, fixtures):
    summary = import_file(conn, fixtures / "corrupted.json")
    assert (summary.inserted, summary.rejected) == (2, 3)


def test_reimport_counts_duplicates_and_notes_previous_import(conn, fixtures):
    first = import_file(conn, fixtures / "valid.csv")
    again = import_file(conn, fixtures / "valid.csv")
    assert first.previously_imported_at is None
    assert again.previously_imported_at is not None
    assert (again.inserted, again.duplicates, again.updated) == (0, 5, 0)
    assert len(search(conn, crit())) == 5


def test_update_policy(conn, write_file):
    old = write_file("old.csv", "transaction_id,event_date,amount\nTX-1,2026-01-01,10\n")
    new = write_file("new.csv", "transaction_id,event_date,amount\nTX-1,2026-01-01,12\n")
    import_file(conn, old)
    summary = import_file(conn, new, "update")
    assert (summary.duplicates, summary.updated) == (1, 1)
    (record,) = find_by_id(conn, "TX-1")
    assert record.amount == 12.0 and record.source_file == "new.csv"


def test_small_batches_give_the_same_result(conn, fixtures):
    summary = import_file(conn, fixtures / "valid.csv", batch_size=2)
    assert summary.inserted == 5


def test_rejection_details_are_capped_but_all_counted(conn, write_file, monkeypatch):
    monkeypatch.setattr(config, "MAX_REJECTIONS_KEPT", 3)
    path = write_file("bad.csv", "transaction_id,event_date\n" + "x,never\n" * 10)
    summary = import_file(conn, path)
    assert summary.rejected == 10 and len(summary.rejections) == 3


def test_assume_tz_and_format_override(conn, write_file):
    path = write_file("ist.log", "transaction_id,event_date\nTX-1,2026-01-01 05:30\n")
    import_file(conn, path, file_format="csv", assume_tz=parse_timezone("+05:30"))
    assert find_by_id(conn, "TX-1")[0].event_date == "2026-01-01T00:00:00Z"


@pytest.mark.parametrize("name", ["missing.csv"])
def test_missing_file(conn, tmp_path, name):
    with pytest.raises(IngestError, match="file not found"):
        import_file(conn, tmp_path / name)


def test_folder_given_as_file(conn, tmp_path):
    with pytest.raises(IngestError, match="not a file"):
        import_file(conn, tmp_path)


def test_bad_policy(conn, fixtures):
    with pytest.raises(AuditSearchError):
        import_file(conn, fixtures / "valid.csv", "merge")


def test_import_paths_handles_folders_and_files(conn, fixtures, tmp_path):
    (tmp_path / "b.json").write_text((fixtures / "valid.json").read_text())
    (tmp_path / "a.csv").write_text((fixtures / "valid.csv").read_text())
    (tmp_path / "notes.md").write_text("ignored")
    summaries = import_paths(conn, [tmp_path, fixtures / "valid.jsonl"])
    assert [s.source_file for s in summaries] == ["a.csv", "b.json", "valid.jsonl"]
    assert sum(s.inserted for s in summaries) == 11


def test_import_paths_empty_folder(conn, tmp_path):
    with pytest.raises(IngestError, match="no .csv or .json files"):
        import_paths(conn, [tmp_path])


def test_import_runs_table_is_filled(conn, fixtures):
    import_file(conn, fixtures / "valid.csv")
    row = conn.execute("SELECT source_file, rows_read, inserted FROM import_runs").fetchone()
    assert tuple(row) == ("valid.csv", 5, 5)


def test_semicolon_csv_rejects_decimal_comma_amounts(conn, fixtures):
    summary = import_file(conn, fixtures / "semicolon.csv")
    assert (summary.inserted, summary.rejected) == (1, 1)
    assert summary.rejections[0].reason == "invalid amount: '5,00'"
    assert find_by_id(conn, "TX-7002")[0].amount == 7.0
