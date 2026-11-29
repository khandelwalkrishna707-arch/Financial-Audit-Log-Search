import io

from audit_search.importer import import_file
from audit_search.menu import Menu


def run_menu(conn, answers):
    inputs = iter(answers)
    out = io.StringIO()

    def ask(prompt):
        out.write(prompt)
        value = next(inputs)
        if isinstance(value, BaseException):
            raise value
        return value

    Menu(conn, input_fn=ask, output=out).run()
    return out.getvalue()


def test_import_search_and_export_flow(conn, fixtures, tmp_path):
    target = tmp_path / "menu.csv"
    out = run_menu(conn, [
        "1", str(fixtures / "valid.csv"), "",
        "2", "TX-1001",
        "3", "TX-2",
        "4", "2026-01-01", "2026-01-31", "deposit",
        "5", str(target),
        "6",
        "0",
    ])
    assert "new records           5" in out
    assert "TX-1001" in out and "2 records found" in out
    assert f"Exported 1 records to {target}" in out
    assert "Records       5" in out and out.rstrip().endswith("Goodbye.")
    assert target.read_text().count("\n") == 2


def test_update_policy_from_menu(conn, fixtures):
    import_file(conn, fixtures / "valid.csv")
    out = run_menu(conn, ["1", str(fixtures / "valid.csv"), "u", "q"])
    assert "policy: update" in out


def test_export_overwrite_prompt(conn, fixtures, tmp_path):
    import_file(conn, fixtures / "valid.csv")
    target = tmp_path / "exists.csv"
    target.write_text("old")
    out = run_menu(conn, ["2", "TX-1001", "5", str(target), "n", "5", str(target), "y", "0"])
    assert "Export cancelled." in out and "Exported 1 records" in out
    assert "TX-1001" in target.read_text()


def test_validation_messages(conn):
    out = run_menu(conn, [
        "9",
        "1", "",
        "4", "2026-01-01", "", "",
        "5",
        "3", " ",
        "1", "/no/such/file.csv", "",
        "0",
    ])
    assert "Unknown option '9'" in out
    assert "No path given." in out
    assert "Both dates are required." in out
    assert "Run a search first" in out
    assert "error: a transaction ID prefix must not be empty" in out
    assert "error: file not found" in out


def test_export_without_path(conn, fixtures):
    import_file(conn, fixtures / "valid.csv")
    out = run_menu(conn, ["2", "TX-1001", "5", " ", "0"])
    assert out.count("No path given.") == 1


def test_eof_and_ctrl_c_exit_cleanly(conn):
    assert "Goodbye." in run_menu(conn, [EOFError()])
    out = run_menu(conn, ["2", KeyboardInterrupt(), "0"])
    assert "Cancelled." in out and "Goodbye." in out
