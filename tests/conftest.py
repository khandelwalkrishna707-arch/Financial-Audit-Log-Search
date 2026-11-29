"""Shared fixtures: an in-memory database, fixture paths and the data generator."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from audit_search.storage.database import connect

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


@pytest.fixture
def conn():
    """A fresh in-memory SQLite database with the schema applied."""
    connection = connect(":memory:")
    yield connection
    connection.close()


@pytest.fixture
def fixtures() -> Path:
    return FIXTURES


@pytest.fixture
def write_file(tmp_path):
    """Write text to a file in a temp folder and return its path."""

    def _write(name: str, content: str | bytes) -> Path:
        path = tmp_path / name
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
        return path

    return _write


@pytest.fixture(scope="session")
def gen():
    """The synthetic data generator in scripts/, loaded as a module."""
    name = "generate_synthetic_data"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module
