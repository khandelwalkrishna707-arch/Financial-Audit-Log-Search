"""Objective: zero unparameterised SQL queries in the codebase.

Every call to execute/executemany/executescript must receive SQL that is a
string literal, a module constant, or a variable assembled from constant
fragments; never an f-string, a %-formatted string or a .format() call.
"""

import ast
from pathlib import Path

import pytest

from audit_search.models import Transaction
from audit_search.search.queries import find_by_id, find_in_range
from audit_search.storage.database import insert_batch
from audit_search.storage.duplicates import DuplicatePolicy

SRC = Path(__file__).resolve().parents[2] / "src" / "audit_search"
EXECUTE_METHODS = {"execute", "executemany", "executescript"}


def _is_dynamic(node: ast.AST) -> bool:
    if isinstance(node, ast.JoinedStr):
        return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        return True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        return node.func.attr == "format"
    if isinstance(node, ast.BinOp):
        return _is_dynamic(node.left) or _is_dynamic(node.right)
    return False


def _sql_calls():
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        assignments: dict[str, list[ast.AST]] = {}
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)) and node.value:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if isinstance(target, ast.Name):
                        assignments.setdefault(target.id, []).append(node.value)
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in EXECUTE_METHODS and node.args):
                yield path, node, assignments


def test_there_are_sql_calls_to_check():
    assert len(list(_sql_calls())) >= 8


def test_no_sql_is_built_with_string_formatting():
    offenders = []
    for path, call, assignments in _sql_calls():
        sql = call.args[0]
        candidates = [sql]
        if isinstance(sql, ast.Name):
            candidates += assignments.get(sql.id, [])
        if any(_is_dynamic(c) for c in candidates):
            offenders.append(f"{path.relative_to(SRC)}:{call.lineno}")
    assert offenders == []


def test_no_formatting_anywhere_near_sql_keywords():
    offenders = []
    for path in sorted(SRC.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.JoinedStr):
                text = "".join(v.value for v in node.values if isinstance(v, ast.Constant))
                upper = text.upper()
                if any(k in upper for k in ("SELECT ", "INSERT ", "UPDATE ", "DELETE ",
                                             " WHERE ", "PRAGMA ")):
                    offenders.append(f"{path.relative_to(SRC)}:{node.lineno}")
    assert offenders == []


@pytest.mark.parametrize(
    "payload",
    ["' OR '1'='1", "TX-1'; DROP TABLE audit_events; --", "%", "_", "\" OR 1=1 --"],
)
def test_injection_payloads_are_treated_as_plain_text(conn, payload):
    insert_batch(conn, [Transaction("TX-1", "2026-01-01T00:00:00Z")], DuplicatePolicy.SKIP)
    assert find_by_id(conn, payload) == []
    assert find_by_id(conn, payload, prefix=True) == []
    assert find_in_range(conn, "2026-01-01", "2026-01-02", user_id=payload) == []
    assert conn.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 1
