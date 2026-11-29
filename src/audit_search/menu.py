"""Interactive terminal menu for reviewers who prefer prompts over flags."""

from __future__ import annotations

import sqlite3
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import TextIO

from audit_search.errors import AuditSearchError
from audit_search.export.csv_writer import write_csv
from audit_search.export.formatter import (
    format_result_footer,
    format_stats,
    format_summary,
    format_table,
)
from audit_search.importer import import_paths
from audit_search.models import Transaction
from audit_search.search.queries import SearchCriteria, build_criteria, search, stats
from audit_search.storage.database import recent_imports

MENU = """
Financial Audit Log Search
  1) Import a log file or folder
  2) Find a transaction ID (exact)
  3) Find transaction IDs by prefix
  4) Search a date range
  5) Export the last results to CSV
  6) Show database statistics
  0) Exit"""


class Menu:
    def __init__(
        self,
        conn: sqlite3.Connection,
        input_fn: Callable[[str], str] | None = None,
        output: TextIO | None = None,
    ) -> None:
        self.conn = conn
        self.ask = input_fn or (lambda prompt: input(prompt))
        self.out = output or sys.stdout
        self.last_results: list[Transaction] = []

    def say(self, text: str = "") -> None:
        print(text, file=self.out)

    def run(self) -> None:
        actions = {
            "1": self.do_import,
            "2": lambda: self.do_find(prefix=False),
            "3": lambda: self.do_find(prefix=True),
            "4": self.do_range,
            "5": self.do_export,
            "6": self.do_stats,
        }
        while True:
            self.say(MENU)
            try:
                choice = self.ask("Choose an option: ").strip()
            except (EOFError, KeyboardInterrupt):
                self.say()
                choice = "0"
            if choice in {"0", "q", "quit", "exit"}:
                self.say("Goodbye.")
                return
            action = actions.get(choice)
            if action is None:
                self.say(f"Unknown option {choice!r}; enter a number from the list.")
                continue
            try:
                action()
            except AuditSearchError as exc:
                self.say(f"error: {exc}")
            except (EOFError, KeyboardInterrupt):
                self.say("\nCancelled.")

    def do_import(self) -> None:
        path = self.ask("Path to a CSV/JSON file or folder: ").strip()
        if not path:
            self.say("No path given.")
            return
        policy = self.ask("On duplicate: [s]kip or [u]pdate? (default skip): ").strip().lower()
        chosen = "update" if policy in {"u", "update"} else "skip"
        for summary in import_paths(self.conn, [path], chosen):
            self.say(format_summary(summary))

    def do_find(self, *, prefix: bool) -> None:
        label = "Transaction ID prefix" if prefix else "Transaction ID"
        value = self.ask(f"{label}: ")
        self._run(build_criteria(transaction_id=value, prefix=prefix))

    def do_range(self) -> None:
        start = self.ask("From date (e.g. 2026-01-01): ")
        end = self.ask("To date (e.g. 2026-03-31): ")
        action = self.ask("Action type filter (optional, e.g. DEPOSIT): ")
        if not start.strip() or not end.strip():
            self.say("Both dates are required.")
            return
        self._run(build_criteria(date_from=start, date_to=end, action_type=action or None))

    def do_export(self) -> None:
        if not self.last_results:
            self.say("Run a search first; there are no results to export.")
            return
        path = self.ask("Export to CSV file: ").strip()
        if not path:
            self.say("No path given.")
            return
        overwrite = False
        if Path(path).expanduser().is_file():
            if self.ask(f"{path} exists. Overwrite? [y/N]: ").strip().lower() != "y":
                self.say("Export cancelled.")
                return
            overwrite = True
        count = write_csv(self.last_results, path, overwrite=overwrite)
        self.say(f"Exported {count} records to {path}")

    def do_stats(self) -> None:
        self.say(format_stats(stats(self.conn), recent_imports(self.conn)))

    def _run(self, criteria: SearchCriteria) -> None:
        started = time.perf_counter()
        self.last_results = search(self.conn, criteria)
        elapsed_ms = (time.perf_counter() - started) * 1000
        self.say(format_table(self.last_results))
        self.say(format_result_footer(len(self.last_results), elapsed_ms))
