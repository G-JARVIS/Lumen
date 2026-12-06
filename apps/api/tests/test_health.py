from fastapi.testclient import TestClient

from lumen_api.main import app


def test_health_returns_200() -> None:
    """GET /health returns HTTP 200 and expected status payload."""
    client = TestClient(app)
    response = client.get("/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "lumen"
    assert "environment" in payload
