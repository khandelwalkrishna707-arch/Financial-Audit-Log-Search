"""Exception types shared by every layer.

The CLI, menu and web dashboard catch :class:`AuditSearchError` and show its
message to the user instead of a traceback.
"""


class AuditSearchError(Exception):
    """Base class for every expected, user-facing error."""


class IngestError(AuditSearchError):
    """A whole input file cannot be read (missing, unreadable, wrong format)."""


class NormalizationError(AuditSearchError, ValueError):
    """A single field value cannot be normalised (bad date, bad amount)."""


class QueryError(AuditSearchError, ValueError):
    """Search criteria are invalid (empty ID, start date after end date...)."""


class ExportError(AuditSearchError):
    """A CSV export could not be written."""


class StorageError(AuditSearchError):
    """The SQLite database cannot be opened or has an unsupported schema."""
