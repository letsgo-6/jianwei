"""健康检查与 OpenAPI 契约测试。"""

from fastapi.testclient import TestClient

from app.main import app


def test_health_endpoint() -> None:
    client = TestClient(app)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["db"]["dialect"] == "sqlite"
    assert body["db"]["journal_mode"] == "wal"
    assert "X-Trace-Id" in resp.headers


def test_openapi_schema_available() -> None:
    client = TestClient(app)
    resp = client.get("/openapi.json")
    assert resp.status_code == 200
    schema = resp.json()
    assert "/api/health" in schema["paths"]
