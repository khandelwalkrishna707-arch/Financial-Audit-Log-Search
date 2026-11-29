"""Parse audit-log timestamps in many formats and normalise them to ISO 8601 UTC.

Every stored ``event_date`` is ``YYYY-MM-DDTHH:MM:SSZ``. Because that text sorts
in chronological order, a plain B-tree index serves date-range queries.

Search bounds are normalised by :func:`normalize_bound` with the same rules, so a
date typed by a reviewer always matches the stored values. The accepted formats
are listed in ``docs/date_formats.md``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, tzinfo
from email.utils import parsedate_to_datetime
from typing import Any

from audit_search.errors import NormalizationError

UTC = timezone.utc
ISO_UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

_TIME = r"(?:[T\s]+(?P<H>\d{1,2}):(?P<M>\d{2})(?::(?P<S>\d{2})(?:[.,](?P<f>\d+))?)?)?"
_TZ = r"\s*(?P<tz>Z|UTC|GMT|[+-]\d{2}(?::?\d{2})?)?"

# 2026-03-14, 2026/03/14, 2026-03-14T09:30:00.123+05:30, 2026-03-14 09:30 UTC
_YEAR_FIRST = re.compile(
    r"^(?P<y>\d{4})(?P<sep>[-/.])(?P<m>\d{1,2})(?P=sep)(?P<d>\d{1,2})" + _TIME + _TZ + "$",
    re.IGNORECASE,
)
# 14/03/2026, 14-03-2026, 14.03.2026 09:30 (always day first, never month first)
_DAY_FIRST = re.compile(
    r"^(?P<d>\d{1,2})(?P<sep>[-/.])(?P<m>\d{1,2})(?P=sep)(?P<y>\d{4})" + _TIME + _TZ + "$",
    re.IGNORECASE,
)
# Compact ISO 8601: 20260314, 20260314T093000Z
_COMPACT = re.compile(
    r"^(?P<y>\d{4})(?P<m>\d{2})(?P<d>\d{2})"
    r"(?:T(?P<H>\d{2})(?P<M>\d{2})(?:(?P<S>\d{2})(?:[.,](?P<f>\d+))?)?)?" + _TZ + "$",
    re.IGNORECASE,
)
# Unix epoch: 10 digits = seconds, 13 digits = milliseconds.
_EPOCH_SECONDS = re.compile(r"^\d{9,10}(?:\.\d+)?$")
_EPOCH_MILLIS = re.compile(r"^\d{12,13}$")
# Month-name formats, e.g. "14 Mar 2026", "Mar 14, 2026 09:30:00", "14-Mar-2026".
_NAMED_MONTH_FORMATS = (
    "%d %b %Y",
    "%d %B %Y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%d-%b-%Y",
    "%d %b %Y %H:%M:%S",
    "%d %b %Y %H:%M",
    "%b %d, %Y %H:%M:%S",
    "%b %d, %Y %H:%M",
    "%d-%b-%Y %H:%M:%S",
)


@dataclass(frozen=True)
class ParsedDate:
    """A parsed timestamp in UTC; ``has_time`` is False for date-only input."""

    value: datetime
    has_time: bool

    def iso(self) -> str:
        return self.value.strftime(ISO_UTC_FORMAT)


def parse_timezone(text: str | None) -> tzinfo:
    """Turn "UTC", "Z", "+05:30", "-0400" or an IANA name like "Asia/Kolkata" into a tzinfo."""
    if text is None or not str(text).strip():
        return UTC
    value = str(text).strip()
    if value.upper() in {"UTC", "Z", "GMT"}:
        return UTC
    if re.fullmatch(r"[+-]\d{2}(?::?\d{2})?", value):
        return _offset(value)
    try:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    except ImportError:  # pragma: no cover - zoneinfo is stdlib on 3.9+
        raise NormalizationError(f"unknown timezone: {value!r}") from None
    try:
        return ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        raise NormalizationError(
            f"unknown timezone: {value!r} (use UTC, an offset like +05:30, or a name like "
            "Asia/Kolkata)"
        ) from None


def parse_date(value: Any, assume_tz: tzinfo = UTC) -> ParsedDate:
    """Parse one timestamp of any supported shape and convert it to UTC.

    ``assume_tz`` is applied to timestamps that carry no offset. Raises
    :class:`NormalizationError` with a readable reason when the value is not a date.
    """
    if value is None or isinstance(value, bool):
        raise NormalizationError("missing date")
    if isinstance(value, (list, tuple)):
        return _from_parts(value, assume_tz)
    if isinstance(value, (int, float)):
        return _from_epoch(float(value), millis=abs(value) >= 1e11)

    text = str(value).strip()
    if not text:
        raise NormalizationError("missing date")

    if _EPOCH_MILLIS.match(text):
        return _from_epoch(float(text), millis=True)
    if _EPOCH_SECONDS.match(text):
        return _from_epoch(float(text), millis=False)

    for pattern in (_YEAR_FIRST, _DAY_FIRST, _COMPACT):
        match = pattern.match(text)
        if match:
            return _from_match(match, text, assume_tz)

    for fmt in _NAMED_MONTH_FORMATS:
        try:
            naive = datetime.strptime(text, fmt)
        except ValueError:
            continue
        return ParsedDate(_to_utc(naive, assume_tz), has_time="%H" in fmt)

    try:  # RFC 2822, e.g. "Sat, 14 Mar 2026 09:30:00 +0530"
        parsed = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        parsed = None
    if parsed is not None:
        return ParsedDate(_to_utc(parsed, assume_tz), has_time=True)

    raise NormalizationError(f"unrecognised date format: {text!r}")


def normalize_date(value: Any, assume_tz: tzinfo = UTC) -> str:
    """Return ``value`` as ``YYYY-MM-DDTHH:MM:SSZ`` (fractional seconds are dropped)."""
    return parse_date(value, assume_tz).iso()


def normalize_bound(value: Any, *, end: bool, assume_tz: tzinfo = UTC) -> str:
    """Normalise a search bound so that ranges are inclusive.

    A date-only end bound such as ``2026-03-31`` covers the whole day, so it
    becomes ``2026-03-31T23:59:59Z``. A start bound becomes midnight.
    """
    parsed = parse_date(value, assume_tz)
    if end and not parsed.has_time:
        return (parsed.value + timedelta(days=1) - timedelta(seconds=1)).strftime(ISO_UTC_FORMAT)
    return parsed.iso()


def _from_match(match: re.Match[str], text: str, assume_tz: tzinfo) -> ParsedDate:
    parts = match.groupdict()
    has_time = parts["H"] is not None
    try:
        naive = datetime(
            int(parts["y"]),
            int(parts["m"]),
            int(parts["d"]),
            int(parts["H"] or 0),
            int(parts["M"] or 0),
            int(parts["S"] or 0),
        )
    except ValueError as exc:
        raise NormalizationError(f"invalid date {text!r}: {exc}") from None
    tz_text = parts["tz"]
    if tz_text:
        zone = UTC if tz_text.upper() in {"Z", "UTC", "GMT"} else _offset(tz_text)
        aware = naive.replace(tzinfo=zone)
        return ParsedDate(aware.astimezone(UTC), has_time)
    return ParsedDate(_to_utc(naive, assume_tz), has_time)


def _from_parts(parts: list[Any] | tuple[Any, ...], assume_tz: tzinfo) -> ParsedDate:
    """Fineract's JSON API sends dates as arrays: [2026, 3, 14] or [2026, 3, 14, 9, 30, 0]."""
    if not 3 <= len(parts) <= 7 or not all(
        isinstance(p, int) and not isinstance(p, bool) for p in parts
    ):
        raise NormalizationError(f"unrecognised date array: {list(parts)!r}")
    year, month, day, hour, minute, second = (list(parts) + [0, 0, 0])[:6]
    try:
        naive = datetime(year, month, day, hour, minute, second)
    except ValueError as exc:
        raise NormalizationError(f"invalid date array {list(parts)!r}: {exc}") from None
    return ParsedDate(_to_utc(naive, assume_tz), has_time=len(parts) > 3)


def _from_epoch(number: float, *, millis: bool) -> ParsedDate:
    seconds = number / 1000 if millis else number
    try:
        moment = datetime.fromtimestamp(int(seconds), tz=UTC)
    except (OverflowError, OSError, ValueError):
        raise NormalizationError(f"epoch timestamp out of range: {number!r}") from None
    return ParsedDate(moment, has_time=True)


def _offset(text: str) -> timezone:
    sign = -1 if text[0] == "-" else 1
    digits = text[1:].replace(":", "")
    hours, minutes = int(digits[:2]), int(digits[2:4] or 0)
    if hours > 23 or minutes > 59:
        raise NormalizationError(f"invalid UTC offset: {text!r}")
    return timezone(sign * timedelta(hours=hours, minutes=minutes))


def _to_utc(moment: datetime, assume_tz: tzinfo) -> datetime:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=assume_tz)
    return moment.astimezone(UTC)
