"""Default settings. Every value can be overridden from the command line."""

from __future__ import annotations

import os

#: SQLite file used when ``--db`` is not given. ``AUDIT_SEARCH_DB`` overrides it.
DEFAULT_DB_PATH: str = os.environ.get("AUDIT_SEARCH_DB", "audit.db")

#: Rows written per SQLite transaction during import.
BATCH_SIZE: int = 1000

#: What to do when an imported record already exists: "skip" or "update".
DEFAULT_DUPLICATE_POLICY: str = "skip"

#: Timezone assumed for timestamps that carry no offset (e.g. "2026-03-14 09:30").
DEFAULT_ASSUME_TZ: str = "UTC"

#: Maximum number of rejected-row details kept per import (all are counted).
MAX_REJECTIONS_KEPT: int = 1000

#: The optional web dashboard only ever listens on the loopback interface.
WEB_HOST: str = "127.0.0.1"
WEB_PORT: int = 5000

#: Rows returned by the web dashboard per search unless the user asks for more.
WEB_DEFAULT_LIMIT: int = 500
