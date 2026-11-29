"""Command-line interface: ``audit-search import | find | range | export | stats | menu | web``.

Exit codes: 0 success, 1 error (bad file, bad date, write failure), 2 bad usage.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import time
from collections.abc import Sequence
from typing import TextIO

from audit_search import __version__, config
from audit_search.errors import AuditSearchError, NormalizationError
from audit_search.export.csv_writer import write_csv
from audit_search.export.formatter import (
    format_result_footer,
    format_stats,
    format_summary,
    format_table,
)
from audit_search.importer import import_paths
from audit_search.normalize.dates import parse_timezone
from audit_search.search.queries import SearchCriteria, build_criteria, search, stats
from audit_search.storage.database import connect, recent_imports


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="audit-search",
        description="Index financial audit logs (CSV/JSON) in a local SQLite file and search them.",
        epilog="Example: audit-search import --file data/samples/audit-2026.csv",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--db",
        default=config.DEFAULT_DB_PATH,
        help="SQLite database file (default: %(default)s, or $AUDIT_SEARCH_DB)",
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    tz = argparse.ArgumentParser(add_help=False)
    tz.add_argument(
        "--assume-tz",
        default=config.DEFAULT_ASSUME_TZ,
        metavar="TZ",
        help="timezone for dates without an offset: UTC, +05:30 or Asia/Kolkata (default: UTC)",
    )

    filters = argparse.ArgumentParser(add_help=False)
    group = filters.add_argument_group("filters")
    group.add_argument("--account", metavar="ID", help="only this account ID")
    group.add_argument("--user", metavar="ID", help="only this user ID")
    group.add_argument("--action", metavar="TYPE", help="only this action type, e.g. DEPOSIT")
    group.add_argument("--min-amount", metavar="N", help="amount at least N")
    group.add_argument("--max-amount", metavar="N", help="amount at most N")
    group.add_argument("--limit", metavar="N", help="return at most N records")

    out = argparse.ArgumentParser(add_help=False)
    out.add_argument("--force", action="store_true", help="overwrite an existing export file")
    out.add_argument(
        "--excel-safe",
        action="store_true",
        help="prefix text cells starting with = + - @ with ' so spreadsheets do not run them",
    )

    p_import = sub.add_parser(
        "import", parents=[tz], help="import CSV/JSON audit logs into the database"
    )
    p_import.add_argument("--file", action="append", default=[], metavar="PATH",
                          help="log file to import (repeatable)")
    p_import.add_argument("--dir", action="append", default=[], metavar="DIR",
                          help="import every .csv/.json/.jsonl file in DIR (repeatable)")
    p_import.add_argument("--on-duplicate", choices=["skip", "update"],
                          default=config.DEFAULT_DUPLICATE_POLICY,
                          help="keep the stored record (skip) or overwrite it (update); "
                               "default: %(default)s")
    p_import.add_argument("--format", choices=["auto", "csv", "json"], default="auto",
                          help="input format (default: detect from the extension)")
    p_import.add_argument("--show-rejects", type=int, default=10, metavar="N",
                          help="list the first N rejected rows (default: %(default)s)")

    p_find = sub.add_parser("find", parents=[tz, filters, out],
                            help="look up a transaction ID (exact or prefix)")
    which = p_find.add_mutually_exclusive_group(required=True)
    which.add_argument("--id", help="exact transaction ID, e.g. TX-98721")
    which.add_argument("--prefix", help="every transaction ID starting with this text")
    p_find.add_argument("--export", metavar="PATH", help="also write the results to a CSV file")

    p_range = sub.add_parser("range", parents=[tz, filters, out],
                             help="list records between two dates (inclusive)")
    p_range.add_argument("--from", dest="date_from", required=True, metavar="DATE",
                         help="start date, e.g. 2026-01-01")
    p_range.add_argument("--to", dest="date_to", required=True, metavar="DATE",
                         help="end date, e.g. 2026-03-31 (the whole day is included)")
    p_range.add_argument("--export", metavar="PATH", help="also write the results to a CSV file")

    p_export = sub.add_parser("export", parents=[tz, filters, out],
                              help="write any search (or the whole database) to CSV")
    p_export.add_argument("--out", required=True, metavar="PATH", help="CSV file to write")
    which = p_export.add_mutually_exclusive_group()
    which.add_argument("--id", help="exact transaction ID")
    which.add_argument("--prefix", help="transaction ID prefix")
    p_export.add_argument("--from", dest="date_from", metavar="DATE", help="start date")
    p_export.add_argument("--to", dest="date_to", metavar="DATE", help="end date")

    sub.add_parser("stats", help="show record counts, date span and recent imports")
    sub.add_parser("menu", help="open the interactive terminal menu")

    p_web = sub.add_parser("web", help="start the optional dashboard on http://127.0.0.1:5000")
    p_web.add_argument("--port", type=int, default=config.WEB_PORT,
                       help="port on 127.0.0.1 (default: %(default)s)")
    return parser


def main(argv: Sequence[str] | None = None, stdout: TextIO | None = None) -> int:
    out = stdout or sys.stdout
    args = build_parser().parse_args(argv)
    try:
        if args.command == "web":
            return _cmd_web(args, out)
        conn = connect(args.db)
        try:
            handler = {
                "import": _cmd_import,
                "find": _cmd_search,
                "range": _cmd_search,
                "export": _cmd_search,
                "stats": _cmd_stats,
                "menu": _cmd_menu,
            }[args.command]
            return handler(conn, args, out)
        finally:
            conn.close()
    except AuditSearchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


def _tz(args: argparse.Namespace):
    try:
        return parse_timezone(args.assume_tz)
    except NormalizationError as exc:
        raise AuditSearchError(str(exc)) from None


def _cmd_import(conn: sqlite3.Connection, args: argparse.Namespace, out: TextIO) -> int:
    paths = list(args.file) + list(args.dir)
    if not paths:
        raise AuditSearchError("give at least one --file PATH or --dir DIR to import")
    summaries = import_paths(
        conn, paths, args.on_duplicate, file_format=args.format, assume_tz=_tz(args)
    )
    for summary in summaries:
        print(format_summary(summary, show_rejects=args.show_rejects), file=out)
    if len(summaries) > 1:
        total_new = sum(s.inserted for s in summaries)
        total_dup = sum(s.duplicates for s in summaries)
        total_rej = sum(s.rejected for s in summaries)
        print(
            f"Total: {len(summaries)} files, {total_new} new, {total_dup} duplicates, "
            f"{total_rej} rejected",
            file=out,
        )
    return 0


def criteria_from_args(args: argparse.Namespace) -> SearchCriteria:
    prefix = getattr(args, "prefix", None)
    return build_criteria(
        transaction_id=prefix if prefix is not None else getattr(args, "id", None),
        prefix=prefix is not None,
        date_from=getattr(args, "date_from", None),
        date_to=getattr(args, "date_to", None),
        account_id=args.account,
        user_id=args.user,
        action_type=args.action,
        min_amount=args.min_amount,
        max_amount=args.max_amount,
        limit=args.limit,
        assume_tz=_tz(args),
    )


def _cmd_search(conn: sqlite3.Connection, args: argparse.Namespace, out: TextIO) -> int:
    criteria = criteria_from_args(args)
    started = time.perf_counter()
    records = search(conn, criteria)
    elapsed_ms = (time.perf_counter() - started) * 1000

    export_path = args.out if args.command == "export" else args.export
    if args.command != "export":
        print(format_table(records), file=out)
        print(format_result_footer(len(records), elapsed_ms, criteria.limit), file=out)
    if export_path:
        count = write_csv(records, export_path, overwrite=args.force, excel_safe=args.excel_safe)
        print(f"Exported {count} record{'s' if count != 1 else ''} to {export_path}", file=out)
    return 0


def _cmd_stats(conn: sqlite3.Connection, args: argparse.Namespace, out: TextIO) -> int:
    print(f"Database: {args.db}", file=out)
    print(format_stats(stats(conn), recent_imports(conn)), file=out)
    return 0


def _cmd_menu(conn: sqlite3.Connection, args: argparse.Namespace, out: TextIO) -> int:
    from audit_search.menu import Menu

    Menu(conn, output=out).run()
    return 0


def _cmd_web(args: argparse.Namespace, out: TextIO) -> int:  # pragma: no cover - blocks
    try:
        from audit_search.web.app import run_server
    except ImportError:
        raise AuditSearchError(
            "the dashboard needs Flask: pip install 'audit-log-search[web]'"
        ) from None
    run_server(args.db, port=args.port)
    return 0
