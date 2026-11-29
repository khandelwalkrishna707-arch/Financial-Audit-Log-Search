"""Data structures shared by every layer, so all layers agree on field names."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Transaction:
    """One normalised audit event, exactly as stored in ``audit_events``.

    ``event_date`` is always ISO 8601 UTC (``YYYY-MM-DDTHH:MM:SSZ``).
    """

    transaction_id: str
    event_date: str
    account_id: str | None = None
    action_type: str | None = None
    amount: float | None = None
    user_id: str | None = None
    source_file: str | None = None
    file_hash: str | None = None
    imported_at: str | None = None

    @property
    def key(self) -> tuple[str, str]:
        """The duplicate key: the same transaction at the same moment."""
        return (self.transaction_id, self.event_date)

    def to_dict(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in TRANSACTION_FIELDS}


#: Column order used for storage, exports and the web API.
TRANSACTION_FIELDS: tuple[str, ...] = (
    "transaction_id",
    "event_date",
    "account_id",
    "action_type",
    "amount",
    "user_id",
    "source_file",
    "file_hash",
    "imported_at",
)


@dataclass(frozen=True)
class RawRecord:
    """A record read from a file before validation. ``location`` is e.g. "line 12"."""

    location: str
    data: dict[str, Any]


@dataclass(frozen=True)
class Rejection:
    """A row that was not imported, with the reason."""

    location: str
    reason: str


@dataclass
class ImportSummary:
    """Counts reported after importing one file."""

    source_file: str
    file_hash: str = ""
    file_format: str = ""
    policy: str = "skip"
    read: int = 0
    inserted: int = 0
    duplicates: int = 0
    updated: int = 0
    rejected: int = 0
    rejections: list[Rejection] = field(default_factory=list)
    elapsed_seconds: float = 0.0
    previously_imported_at: str | None = None

    @property
    def accepted(self) -> int:
        """Rows that passed validation (new rows plus duplicates)."""
        return self.inserted + self.duplicates
