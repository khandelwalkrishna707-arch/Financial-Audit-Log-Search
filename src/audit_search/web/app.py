"""A small local dashboard over the same search and export code the CLI uses.

Privacy guards:

* the server only ever binds to 127.0.0.1, never 0.0.0.0;
* requests whose ``Host`` header is not ``127.0.0.1``/``localhost`` are refused,
  which blocks DNS-rebinding pages from reading the data through the browser;
* responses carry a strict Content-Security-Policy and are never cached.
"""

from __future__ import annotations

import io
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from flask import Flask, Response, g, jsonify, render_template, request

from audit_search import __version__, config
from audit_search.errors import AuditSearchError, NormalizationError
from audit_search.export.csv_writer import write_rows
from audit_search.normalize.dates import parse_timezone
from audit_search.search.queries import SearchCriteria, build_criteria, search, stats
from audit_search.storage.database import connect

LOCAL_HOSTNAMES = {"127.0.0.1", "localhost"}
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
    "form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


def create_app(db_path: str | Path) -> Flask:
    app = Flask(__name__)
    app.config["DB_PATH"] = str(db_path)
    connect(app.config["DB_PATH"]).close()  # fail fast and create the schema

    def db() -> sqlite3.Connection:
        if "db" not in g:
            g.db = connect(app.config["DB_PATH"])
        return g.db

    @app.teardown_appcontext
    def close_db(_exc: BaseException | None) -> None:
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()

    @app.before_request
    def only_local_hosts() -> Any:
        hostname = (request.host or "").rsplit(":", 1)[0].strip("[]").lower()
        if hostname not in LOCAL_HOSTNAMES:
            return jsonify(error="this dashboard only answers on 127.0.0.1"), 403
        return None

    @app.after_request
    def security_headers(response: Response) -> Response:
        response.headers.update(SECURITY_HEADERS)
        return response

    @app.errorhandler(AuditSearchError)
    def bad_request(exc: AuditSearchError) -> Any:
        return jsonify(error=str(exc)), 400

    @app.get("/")
    def index() -> str:
        return render_template("index.html", stats=stats(db()), version=__version__)

    @app.get("/api/stats")
    def api_stats() -> Any:
        return jsonify(stats(db()))

    @app.get("/api/search")
    def api_search() -> Any:
        criteria = criteria_from_request(default_limit=config.WEB_DEFAULT_LIMIT)
        started = datetime.now(timezone.utc)
        records = search(db(), criteria)
        elapsed = (datetime.now(timezone.utc) - started).total_seconds() * 1000
        return jsonify(
            count=len(records),
            limit=criteria.limit,
            truncated=criteria.limit is not None and len(records) >= criteria.limit,
            elapsed_ms=round(elapsed, 2),
            records=[r.to_dict() for r in records],
        )

    @app.get("/api/export")
    def api_export() -> Response:
        records = search(db(), criteria_from_request(default_limit=None))
        buffer = io.StringIO()
        write_rows(buffer, records, excel_safe=request.args.get("excel_safe") == "1")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        return Response(
            buffer.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": f'attachment; filename="audit-export-{stamp}.csv"'},
        )

    return app


def criteria_from_request(default_limit: int | None) -> SearchCriteria:
    args = request.args
    mode = args.get("mode", "range")
    if mode not in {"id", "prefix", "range"}:
        raise AuditSearchError("mode must be id, prefix or range")
    if mode in {"id", "prefix"} and not args.get("id", "").strip():
        raise AuditSearchError("enter a transaction ID")
    try:
        tz = parse_timezone(args.get("tz"))
    except NormalizationError as exc:
        raise AuditSearchError(str(exc)) from None
    return build_criteria(
        transaction_id=args.get("id") if mode != "range" else None,
        prefix=mode == "prefix",
        date_from=args.get("from"),
        date_to=args.get("to"),
        account_id=args.get("account"),
        user_id=args.get("user"),
        action_type=args.get("action"),
        min_amount=args.get("min"),
        max_amount=args.get("max"),
        limit=args.get("limit") or default_limit,
        assume_tz=tz,
    )


def run_server(db_path: str | Path, port: int = config.WEB_PORT) -> None:  # pragma: no cover
    app = create_app(db_path)
    print(f"Dashboard: http://{config.WEB_HOST}:{port}  (Ctrl+C to stop)")
    app.run(host=config.WEB_HOST, port=port, debug=False, use_reloader=False)
