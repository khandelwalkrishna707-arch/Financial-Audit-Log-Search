"""Render results, import summaries and statistics as plain-text terminal output."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from audit_search.export.csv_writer import format_amount
from audit_search.models import ImportSummary, Transaction

DISPLAY_COLUMNS: tuple[tuple[str, str], ...] = (
    ("transaction_id", "TRANSACTION ID"),
    ("event_date", "EVENT DATE (UTC)"),
    ("account_id", "ACCOUNT"),
    ("action_type", "ACTION"),
    ("amount", "AMOUNT"),
    ("user_id", "USER"),
)
MAX_CELL_WIDTH = 32
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def safe_text(value: Any) -> str:
    """Make a value safe to print: control characters (e.g. ANSI escapes) become visible."""
    text = "" if value is None else str(value)
    return _CONTROL_CHARS.sub(lambda m: f"\\x{ord(m.group()):02x}", text)


def _cell(record: Transaction, column: str) -> str:
    if column == "amount":
        return format_amount(record.amount)
    text = safe_text(getattr(record, column))
    if len(text) > MAX_CELL_WIDTH:
        text = text[: MAX_CELL_WIDTH - 1] + "…"
    return text


def format_table(records: Sequence[Transaction]) -> str:
    """Aligned columns; amounts are right-aligned."""
    if not records:
        return "No matching records."
    rows = [[_cell(r, column) for column, _ in DISPLAY_COLUMNS] for r in records]
    headers = [title for _, title in DISPLAY_COLUMNS]
    widths = [max(len(headers[i]), *(len(row[i]) for row in rows)) for i in range(len(headers))]
    amount_index = [c for c, _ in DISPLAY_COLUMNS].index("amount")

    def line(cells: list[str]) -> str:
        parts = [
            cell.rjust(widths[i]) if i == amount_index else cell.ljust(widths[i])
            for i, cell in enumerate(cells)
        ]
        return "  ".join(parts).rstrip()

    out = [line(headers), "  ".join("-" * w for w in widths)]
    out.extend(line(row) for row in rows)
    return "\n".join(out)


def format_result_footer(count: int, elapsed_ms: float, limit: int | None = None) -> str:
    noun = "record" if count == 1 else "records"
    note = f" (limited to {limit})" if limit is not None and count >= limit else ""
    return f"{count} {noun} found in {elapsed_ms:.1f} ms{note}"


def format_summary(summary: ImportSummary, show_rejects: int = 10) -> str:
    """The import summary: accepted, rejected and duplicate rows."""
    lines = [f"Imported {safe_text(summary.source_file)} ({summary.file_format})"]
    if summary.previously_imported_at:
        lines.append(
            f"  note: this exact file was already imported at {summary.previously_imported_at}"
        )
    lines += [
        f"  rows read        {summary.read:>8}",
        f"  accepted         {summary.accepted:>8}",
        f"    new records    {summary.inserted:>8}",
        f"    duplicates     {summary.duplicates:>8}   (policy: {summary.policy}"
        + (f", {summary.updated} updated)" if summary.policy == "update" else ", kept existing)"),
        f"  rejected         {summary.rejected:>8}",
        f"  time             {summary.elapsed_seconds:>8.2f} s",
    ]
    if summary.rejections and show_rejects > 0:
        lines.append("  rejected rows:")
        for rejection in summary.rejections[:show_rejects]:
            lines.append(f"    {rejection.location}: {safe_text(rejection.reason)}")
        hidden = summary.rejected - min(show_rejects, len(summary.rejections))
        if hidden > 0:
            lines.append(f"    ... and {hidden} more")
    return "\n".join(lines)


def format_stats(info: dict[str, Any], imports: Sequence[Any] = ()) -> str:
    lines = [
        f"Records       {info['records']}",
        f"Transactions  {info['transactions']}",
        f"Source files  {info['files']}",
        f"Earliest      {info['earliest'] or '-'}",
        f"Latest        {info['latest'] or '-'}",
    ]
    if info["actions"]:
        lines.append("By action:")
        width = max(len(safe_text(a)) for a in info["actions"])
        for action, count in info["actions"].items():
            lines.append(f"  {safe_text(action).ljust(width)}  {count:>8}")
    if imports:
        lines.append("Recent imports:")
        for run in imports:
            lines.append(
                f"  {run['imported_at']}  {safe_text(run['source_file'])}  "
                f"read={run['rows_read']} new={run['inserted']} dup={run['duplicates']} "
                f"rejected={run['rejected']}"
            )
    return "\n".join(lines)
