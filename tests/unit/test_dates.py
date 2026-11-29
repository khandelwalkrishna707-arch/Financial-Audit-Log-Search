from datetime import timedelta, timezone

import pytest

from audit_search.errors import NormalizationError
from audit_search.normalize.dates import (
    normalize_bound,
    normalize_date,
    parse_date,
    parse_timezone,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2026-03-14T09:30:00Z", "2026-03-14T09:30:00Z"),
        ("2026-03-14T09:30:00z", "2026-03-14T09:30:00Z"),
        ("2026-03-14T09:30:00.987654Z", "2026-03-14T09:30:00Z"),
        ("2026-03-14T09:30:00,5Z", "2026-03-14T09:30:00Z"),
        ("2026-03-14T15:00:00+05:30", "2026-03-14T09:30:00Z"),
        ("2026-03-14T15:00:00+0530", "2026-03-14T09:30:00Z"),
        ("2026-03-14T05:30:00-04", "2026-03-14T09:30:00Z"),
        ("2026-03-14 09:30:00", "2026-03-14T09:30:00Z"),
        ("2026-03-14 09:30", "2026-03-14T09:30:00Z"),
        ("2026-03-14 09:30:00 UTC", "2026-03-14T09:30:00Z"),
        ("2026-03-14", "2026-03-14T00:00:00Z"),
        ("2026/03/14", "2026-03-14T00:00:00Z"),
        ("2026-3-4", "2026-03-04T00:00:00Z"),
        ("14/03/2026", "2026-03-14T00:00:00Z"),
        ("14-03-2026 09:30", "2026-03-14T09:30:00Z"),
        ("14.03.2026 09:30:15", "2026-03-14T09:30:15Z"),
        ("01/02/2026", "2026-02-01T00:00:00Z"),  # always day first
        ("20260314", "2026-03-14T00:00:00Z"),
        ("20260314T093000Z", "2026-03-14T09:30:00Z"),
        ("14 Mar 2026", "2026-03-14T00:00:00Z"),
        ("14 March 2026", "2026-03-14T00:00:00Z"),
        ("Mar 14, 2026 09:30:00", "2026-03-14T09:30:00Z"),
        ("14-Mar-2026", "2026-03-14T00:00:00Z"),
        ("Sat, 14 Mar 2026 15:00:00 +0530", "2026-03-14T09:30:00Z"),
        ("1773480600", "2026-03-14T09:30:00Z"),
        ("1773480600000", "2026-03-14T09:30:00Z"),
        (1773480600, "2026-03-14T09:30:00Z"),
        (1773480600000, "2026-03-14T09:30:00Z"),
        (1773480600.75, "2026-03-14T09:30:00Z"),
        ([2026, 3, 14], "2026-03-14T00:00:00Z"),
        ([2026, 3, 14, 9, 30, 0], "2026-03-14T09:30:00Z"),
        ((2026, 3, 14, 9, 30, 0, 123), "2026-03-14T09:30:00Z"),
        ("  2026-03-14T09:30:00Z  ", "2026-03-14T09:30:00Z"),
    ],
)
def test_supported_formats_normalise_to_iso_utc(raw, expected):
    assert normalize_date(raw) == expected


def test_offset_crossing_midnight_changes_the_utc_date():
    assert normalize_date("2026-01-01T02:00:00+05:30") == "2025-12-31T20:30:00Z"


@pytest.mark.parametrize(
    "raw",
    [None, "", "   ", True, "yesterday", "2026-02-30", "2026-13-01", "32/01/2026",
     "2026-03-14T25:00:00Z", "2026-03-14T09:30:00+25:00", [2026, 3], [2026, "3", 14],
     [2026, 2, 30], "12345", {"date": "2026-01-01"}],
)
def test_invalid_dates_raise_a_readable_error(raw):
    with pytest.raises(NormalizationError):
        normalize_date(raw)


def test_out_of_range_epoch_is_rejected():
    with pytest.raises(NormalizationError, match="out of range"):
        normalize_date(10**20)


def test_assume_tz_applies_only_to_naive_values():
    ist = timezone(timedelta(hours=5, minutes=30))
    assert normalize_date("2026-03-14 15:00:00", ist) == "2026-03-14T09:30:00Z"
    assert normalize_date("2026-03-14T15:00:00Z", ist) == "2026-03-14T15:00:00Z"
    assert normalize_date([2026, 3, 14, 15, 0, 0], ist) == "2026-03-14T09:30:00Z"


def test_has_time_flag():
    assert parse_date("2026-03-14").has_time is False
    assert parse_date("2026-03-14 00:00").has_time is True
    assert parse_date("14 Mar 2026").has_time is False
    assert parse_date([2026, 3, 14]).has_time is False


def test_end_bound_covers_the_whole_day():
    assert normalize_bound("2026-03-31", end=True) == "2026-03-31T23:59:59Z"
    assert normalize_bound("2026-03-31", end=False) == "2026-03-31T00:00:00Z"
    assert normalize_bound("2026-03-31 12:00", end=True) == "2026-03-31T12:00:00Z"


def test_bounds_respect_assumed_timezone():
    ist = parse_timezone("+05:30")
    assert normalize_bound("2026-01-01", end=False, assume_tz=ist) == "2025-12-31T18:30:00Z"
    assert normalize_bound("2026-01-01", end=True, assume_tz=ist) == "2026-01-01T18:29:59Z"


@pytest.mark.parametrize(
    ("text", "offset_hours"),
    [(None, 0), ("", 0), ("UTC", 0), ("z", 0), ("+05:30", 5.5), ("-0400", -4), ("+01", 1)],
)
def test_parse_timezone_offsets(text, offset_hours):
    from datetime import datetime

    tz = parse_timezone(text)
    assert tz.utcoffset(datetime(2026, 1, 1)) == timedelta(hours=offset_hours)


def test_parse_timezone_iana_name():
    tz = parse_timezone("Asia/Kolkata")
    assert normalize_date("2026-03-14 15:00", tz) == "2026-03-14T09:30:00Z"


def test_parse_timezone_rejects_unknown_names():
    with pytest.raises(NormalizationError, match="unknown timezone"):
        parse_timezone("Mars/Olympus")
    with pytest.raises(NormalizationError):
        parse_timezone("+99:00")
