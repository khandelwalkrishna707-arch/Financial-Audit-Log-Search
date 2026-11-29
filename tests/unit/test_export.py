import csv
import io
import os

import pytest

from audit_search.errors import ExportError
from audit_search.export import csv_writer
from audit_search.export.csv_writer import EXPORT_COLUMNS, format_amount, write_csv, write_rows
from audit_search.export.formatter import (
    format_result_footer,
    format_stats,
    format_summary,
    format_table,
    safe_text,
)
from audit_search.models import ImportSummary, Rejection, Transaction

TRICKY = Transaction(
    transaction_id='TX-"quoted"',
    event_date="2026-01-01T00:00:00Z",
    account_id="ACC, with comma",
    action_type="DEPOSIT",
    amount=1250.5,
    user_id="line1\nline2",
    source_file="=HYPERLINK(\"x\")",
)


def read_back(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.reader(fh))


def test_header_is_stable_and_values_round_trip(tmp_path):
    out = tmp_path / "out.csv"
    assert write_csv([TRICKY, Transaction("TX-2", "2026-01-02T00:00:00Z")], out) == 2
    rows = read_back(out)
    assert tuple(rows[0]) == EXPORT_COLUMNS
    assert rows[1][:6] == ['TX-"quoted"', "2026-01-01T00:00:00Z", "ACC, with comma", "DEPOSIT",
                           "1250.50", "line1\nline2"]
    assert rows[2] == ["TX-2", "2026-01-02T00:00:00Z", "", "", "", "", "", "", ""]
    assert all(len(r) == len(EXPORT_COLUMNS) for r in rows)


def test_empty_results_still_write_the_header(tmp_path):
    out = tmp_path / "empty.csv"
    assert write_csv([], out) == 0
    assert read_back(out) == [list(EXPORT_COLUMNS)]


@pytest.mark.parametrize(
    ("amount", "text"),
    [(None, ""), (0.0, "0.00"), (1250.5, "1250.50"), (-75.0, "-75.00"), (0.125, "0.125"),
     (12345678.91, "12345678.91")],
)
def test_format_amount(amount, text):
    assert format_amount(amount) == text


def test_refuses_to_overwrite_without_permission(tmp_path):
    out = tmp_path / "out.csv"
    out.write_text("evidence")
    with pytest.raises(ExportError, match="already exists"):
        write_csv([TRICKY], out)
    assert out.read_text() == "evidence"
    write_csv([TRICKY], out, overwrite=True)
    assert len(read_back(out)) == 2


def test_creates_missing_folders(tmp_path):
    out = tmp_path / "exports" / "q1" / "report.csv"
    write_csv([TRICKY], out)
    assert out.exists()


def test_folder_as_target_is_an_error(tmp_path):
    with pytest.raises(ExportError, match="folder"):
        write_csv([TRICKY], tmp_path)


def test_write_errors_are_reported_and_leave_no_partial_file(tmp_path, monkeypatch):
    def broken(fh, records, excel_safe=False):
        fh.write("partial")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(csv_writer, "write_rows", broken)
    out = tmp_path / "out.csv"
    with pytest.raises(ExportError, match="No space left"):
        write_csv([TRICKY], out)
    assert os.listdir(tmp_path) == []


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs POSIX permissions")
def test_unwritable_folder(tmp_path):
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        with pytest.raises(ExportError, match="cannot write"):
            write_csv([TRICKY], locked / "out.csv")
    finally:
        locked.chmod(0o700)


def test_excel_safe_mode_neutralises_formulas_but_not_amounts():
    buffer = io.StringIO()
    record = Transaction("=1+1", "2026-01-01T00:00:00Z", "@acc", "+X", -5.0, "-user")
    write_rows(buffer, [record], excel_safe=True)
    row = list(csv.reader(io.StringIO(buffer.getvalue())))[1]
    assert row[:6] == ["'=1+1", "2026-01-01T00:00:00Z", "'@acc", "'+X", "-5.00", "'-user"]
    plain = io.StringIO()
    write_rows(plain, [record])
    assert list(csv.reader(io.StringIO(plain.getvalue())))[1][0] == "=1+1"


def test_table_alignment_and_empty_message():
    assert format_table([]) == "No matching records."
    table = format_table([TRICKY, Transaction("TX-2", "2026-01-02T00:00:00Z", amount=5.0)])
    lines = table.splitlines()
    assert lines[0].startswith("TRANSACTION ID")
    assert set(lines[1].replace(" ", "")) == {"-"}
    assert lines[2].index("1250.50") + len("1250.50") == lines[3].index("5.00") + len("5.00")
    assert "line1\\x0aline2" in table


def test_long_cells_are_truncated():
    table = format_table([Transaction("X" * 80, "2026-01-01T00:00:00Z")])
    assert "X" * 31 + "…" in table and "X" * 33 not in table


def test_control_characters_are_made_visible():
    assert safe_text("ok\x1b[31mred") == "ok\\x1b[31mred"
    assert safe_text(None) == ""


def test_footer():
    assert format_result_footer(1, 0.25) == "1 record found in 0.2 ms"
    assert format_result_footer(5, 1.0, limit=5).endswith("(limited to 5)")
    assert "limited" not in format_result_footer(3, 1.0, limit=5)


def test_summary_text():
    summary = ImportSummary(
        source_file="a.csv", file_format="csv", policy="update", read=5, inserted=2,
        duplicates=1, updated=1, rejected=2,
        rejections=[Rejection("line 3", "missing date"), Rejection("line 4", "bad\x07")],
        previously_imported_at="2026-01-01T00:00:00Z",
    )
    text = format_summary(summary, show_rejects=1)
    assert "already imported at 2026-01-01T00:00:00Z" in text
    assert "accepted                3" in text
    assert "(policy: update, 1 updated)" in text
    assert "line 3: missing date" in text and "... and 1 more" in text
    assert "rejected rows" not in format_summary(summary, show_rejects=0)


def test_stats_text():
    text = format_stats(
        {"records": 2, "transactions": 2, "files": 1, "earliest": None, "latest": None,
         "actions": {"DEPOSIT": 2}},
        [{"imported_at": "2026-01-01T00:00:00Z", "source_file": "a.csv", "rows_read": 2,
          "inserted": 2, "duplicates": 0, "rejected": 0}],
    )
    assert "Earliest      -" in text and "DEPOSIT" in text and "a.csv" in text
