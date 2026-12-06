"""统一错误信封测试。"""

from fastapi.testclient import TestClient

from app.core.errors import AppError
from app.main import create_app


def test_404_returns_error_envelope() -> None:
    client = TestClient(create_app())
    resp = client.get("/api/non-existent-route")
    assert resp.status_code == 404
    body = resp.json()
    assert set(body.keys()) == {"error"}
    assert body["error"]["code"] == "E_HTTP_404"


def test_app_error_returns_error_envelope() -> None:
    test_app = create_app()

    @test_app.get("/api/_test_app_error")
    def trigger_error() -> None:
        raise AppError(
            code="E_TEST_CASE",
            message="测试错误",
            status_code=422,
            details={"field": "x"},
        )

    client = TestClient(test_app)
    resp = client.get("/api/_test_app_error")
    assert resp.status_code == 422
    assert resp.json() == {
        "error": {
            "code": "E_TEST_CASE",
            "message": "测试错误",
            "details": {"field": "x"},
        }
    }
