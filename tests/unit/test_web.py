import csv
import io

import pytest

pytest.importorskip("flask")

from audit_search.importer import import_file  # noqa: E402
from audit_search.storage.database import connect  # noqa: E402
from audit_search.web.app import create_app  # noqa: E402


@pytest.fixture
def client(tmp_path, fixtures):
    db = tmp_path / "web.db"
    conn = connect(db)
    import_file(conn, fixtures / "valid.csv")
    conn.close()
    app = create_app(db)
    app.testing = True
    return app.test_client()


def test_index_page(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"Audit Log Search" in response.data and b"2026-01-05T09:00:00Z" in response.data
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Cache-Control"] == "no-store"


def test_static_files(client):
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/style.css").status_code == 200


def test_search_modes(client):
    exact = client.get("/api/search?mode=id&id=TX-1001").get_json()
    assert exact["count"] == 1 and exact["records"][0]["amount"] == 500.0
    prefix = client.get("/api/search?mode=prefix&id=TX-2").get_json()
    assert [r["transaction_id"] for r in prefix["records"]] == ["TX-2001", "TX-2002"]
    ranged = client.get("/api/search?mode=range&from=2026-01-01&to=2026-01-31&action=deposit")
    assert [r["transaction_id"] for r in ranged.get_json()["records"]] == ["TX-1001"]


def test_search_limit_and_truncation(client):
    body = client.get("/api/search?limit=2").get_json()
    assert body["count"] == 2 and body["truncated"] is True and body["limit"] == 2
    assert client.get("/api/search").get_json()["limit"] == 500


@pytest.mark.parametrize(
    ("query", "message"),
    [
        ("mode=id", "enter a transaction ID"),
        ("mode=bogus", "mode must be"),
        ("from=2026-05-01&to=2026-01-01", "after end date"),
        ("tz=Nowhere/City", "unknown timezone"),
        ("min=abc", "invalid amount"),
    ],
)
def test_search_errors_are_400_json(client, query, message):
    response = client.get("/api/search?" + query)
    assert response.status_code == 400 and message in response.get_json()["error"]


def test_export_download(client):
    response = client.get("/api/export?mode=range&from=2026-01-01&to=2026-12-31&excel_safe=1")
    assert response.status_code == 200 and response.mimetype == "text/csv"
    assert response.headers["Content-Disposition"].startswith("attachment; filename=")
    rows = list(csv.reader(io.StringIO(response.get_data(as_text=True))))
    assert rows[0][0] == "transaction_id" and len(rows) == 6


def test_stats_api(client):
    assert client.get("/api/stats").get_json()["records"] == 5


@pytest.mark.parametrize("host", ["evil.example", "192.168.1.5:5000", "127.0.0.1.evil.com"])
def test_foreign_host_headers_are_refused(client, host):
    response = client.get("/api/search", headers={"Host": host})
    assert response.status_code == 403


@pytest.mark.parametrize("host", ["127.0.0.1:5000", "localhost:5000", "localhost"])
def test_local_host_headers_are_allowed(client, host):
    assert client.get("/api/stats", headers={"Host": host}).status_code == 200
