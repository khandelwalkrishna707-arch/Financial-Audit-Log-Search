import csv
import io
import runpy
import sys

import pytest

from audit_search import __version__
from audit_search.cli import build_parser, main


@pytest.fixture
def db(tmp_path):
    return str(tmp_path / "audit.db")


def run(db, *args):
    out = io.StringIO()
    code = main(["--db", db, *args], stdout=out)
    return code, out.getvalue()


@pytest.fixture
def loaded(db, fixtures):
    code, _ = run(db, "import", "--file", str(fixtures / "valid.csv"))
    assert code == 0
    return db


def test_import_prints_a_summary(db, fixtures):
    code, out = run(db, "import", "--file", str(fixtures / "corrupted.csv"), "--show-rejects", "2")
    assert code == 0
    assert "rows read               8" in out and "rejected                6" in out
    assert "line 3: missing transaction ID" in out and "... and 4 more" in out


def test_import_several_files_prints_a_total(db, fixtures):
    code, out = run(db, "import", "--file", str(fixtures / "valid.csv"),
                    "--file", str(fixtures / "valid.json"), "--on-duplicate", "update")
    assert code == 0 and "Total: 2 files, 8 new, 0 duplicates, 0 rejected" in out


def test_import_folder(db, tmp_path, fixtures):
    folder = tmp_path / "logs"
    folder.mkdir()
    (folder / "a.jsonl").write_text((fixtures / "valid.jsonl").read_text())
    code, out = run(db, "import", "--dir", str(folder), "--format", "json")
    assert code == 0 and "new records           3" in out


def test_import_needs_a_path(db, capsys):
    assert run(db, "import")[0] == 1
    assert "--file" in capsys.readouterr().err


def test_find_exact_and_prefix(loaded):
    code, out = run(loaded, "find", "--id", "TX-1002")
    assert code == 0 and "TX-1002" in out and "1250.75" in out and "1 record found" in out
    code, out = run(loaded, "find", "--prefix", "TX-10")
    assert code == 0 and "3 records found" in out


def test_find_requires_exactly_one_of_id_or_prefix(loaded, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--db", loaded, "find"])
    assert exc.value.code == 2
    with pytest.raises(SystemExit):
        main(["--db", loaded, "find", "--id", "A", "--prefix", "B"])


def test_find_no_results(loaded):
    code, out = run(loaded, "find", "--id", "NOPE")
    assert code == 0 and "No matching records." in out and "0 records" in out


def test_range_with_filters_and_export(loaded, tmp_path):
    target = tmp_path / "q1.csv"
    code, out = run(loaded, "range", "--from", "2026-01-01", "--to", "2026-03-31",
                    "--user", "user-01", "--export", str(target))
    assert code == 0 and "2 records found" in out and f"Exported 2 records to {target}" in out
    rows = list(csv.DictReader(target.open(newline="")))
    assert [r["transaction_id"] for r in rows] == ["TX-1001", "TX-1003"]


def test_range_limit(loaded):
    code, out = run(loaded, "range", "--from", "2026-01-01", "--to", "2026-12-31", "--limit", "2")
    assert code == 0 and "(limited to 2)" in out


def test_range_errors_exit_with_code_1(loaded, capsys):
    assert run(loaded, "range", "--from", "2026-04-01", "--to", "2026-01-01")[0] == 1
    assert "after end date" in capsys.readouterr().err
    assert run(loaded, "range", "--from", "soon", "--to", "2026-01-01")[0] == 1
    assert run(loaded, "range", "--from", "2026-01-01", "--to", "2026-01-02",
               "--assume-tz", "Nowhere/City")[0] == 1
    assert "unknown timezone" in capsys.readouterr().err


def test_export_command(loaded, tmp_path, capsys):
    target = tmp_path / "all.csv"
    code, out = run(loaded, "export", "--out", str(target))
    assert code == 0 and out.strip() == f"Exported 5 records to {target}"
    assert run(loaded, "export", "--out", str(target))[0] == 1
    assert "already exists" in capsys.readouterr().err
    code, out = run(loaded, "export", "--out", str(target), "--force", "--prefix", "TX-2",
                    "--from", "2026-01-01", "--excel-safe")
    assert code == 0 and "Exported 2 records" in out


def test_stats(loaded):
    code, out = run(loaded, "stats")
    assert code == 0 and "Records       5" in out and "valid.csv" in out


def test_bad_database_path(tmp_path, capsys):
    code = main(["--db", str(tmp_path / "missing" / "a.db"), "stats"])
    assert code == 1 and "does not exist" in capsys.readouterr().err


def test_menu_command(loaded, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda prompt: "0")
    code, out = run(loaded, "menu")
    assert code == 0 and "Goodbye." in out


def test_keyboard_interrupt(loaded, monkeypatch, capsys):
    def boom(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr("audit_search.cli.search", boom)
    assert run(loaded, "find", "--id", "X")[0] == 130


def test_version_and_help(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0 and __version__ in capsys.readouterr().out
    help_text = build_parser().format_help()
    for command in ("import", "find", "range", "export", "stats", "menu", "web"):
        assert command in help_text


def test_python_dash_m_entry_point(loaded, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["audit_search", "--db", loaded, "stats"])
    with pytest.raises(SystemExit) as exc:
        runpy.run_module("audit_search", run_name="__main__")
    assert exc.value.code == 0 and "Records" in capsys.readouterr().out
