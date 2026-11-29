# Accepted date formats and timezone rules

Every timestamp is converted once, at import, to **ISO 8601 UTC**:
`YYYY-MM-DDTHH:MM:SSZ` (for example `2026-03-14T09:30:00Z`). Search dates typed
on the command line, in the menu or in the dashboard go through the same code
(`src/audit_search/normalize/dates.py`), so they always match stored values.

## Formats

| Example input | Stored as | Notes |
|---|---|---|
| `2026-03-14T09:30:00Z` | `2026-03-14T09:30:00Z` | ISO 8601, `Z`/`UTC`/`GMT` suffix |
| `2026-03-14T15:00:00+05:30` | `2026-03-14T09:30:00Z` | offsets `+05:30`, `+0530`, `+05` |
| `2026-03-14T09:30:00.987Z` | `2026-03-14T09:30:00Z` | fractional seconds are dropped |
| `2026-03-14 09:30:00` / `2026-03-14 09:30` | `2026-03-14T09:30:00Z` | no offset: see *assumed timezone* |
| `2026-03-14`, `2026/03/14`, `2026-3-4` | `2026-03-14T00:00:00Z` | date only = midnight |
| `14/03/2026`, `14-03-2026`, `14.03.2026 09:30` | `2026-03-14T…` | **always day first** |
| `20260314`, `20260314T093000Z` | `2026-03-14T…` | compact ISO 8601 |
| `14 Mar 2026`, `Mar 14, 2026 09:30:00`, `14-Mar-2026` | `2026-03-14T…` | English month names |
| `Sat, 14 Mar 2026 15:00:00 +0530` | `2026-03-14T09:30:00Z` | RFC 2822 (email style) |
| `1773480600` / `1773480600000` | `2026-03-14T09:30:00Z` | Unix epoch seconds (9–10 digits) or milliseconds (12–13 digits) |
| `[2026, 3, 14]`, `[2026, 3, 14, 9, 30, 0]` | `2026-03-14T…` | Apache Fineract JSON date arrays |

### Not supported (rejected, never guessed)

* **Month-first dates** such as `03/14/2026`. `01/02/2026` is always 1 February.
  Convert US-style exports first.
* 12-hour clock times (`09:30 PM`), two-digit years (`14/03/26`), and words like
  `yesterday`.
* Impossible dates (`2026-02-30`, `25:00`) are rejected with the reason shown in
  the import summary.

## Assumed timezone

A timestamp with no offset (`2026-03-14 09:30`, a Fineract array, a date-only
value) is read as **UTC** by default. If an export was written in local time,
say so on import and on search:

```bash
audit-search import --file branch-log.csv --assume-tz +05:30
audit-search import --file branch-log.csv --assume-tz Asia/Kolkata   # IANA names follow DST
audit-search range --from 2026-01-01 --to 2026-01-31 --assume-tz Asia/Kolkata
```

Timestamps that carry their own offset or `Z` are never shifted by `--assume-tz`.

## Inclusive ranges

`range --from A --to B` returns records with `A <= event_date <= B`.

* A date-only start means the first second of that day: `2026-01-01` →
  `2026-01-01T00:00:00Z`.
* A date-only end covers the whole day: `2026-03-31` → `2026-03-31T23:59:59Z`.
* A bound with a time is used exactly as given.
* A start after the end is an error, not an empty result.

Results are sorted by `event_date`, then `transaction_id`, so the same search
always returns rows in the same order.
