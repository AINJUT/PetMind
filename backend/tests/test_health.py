from fastapi.testclient import TestClient

from petmind.main import app


def test_live_has_request_id_even_when_dependencies_are_irrelevant():
    with TestClient(app) as client:
        response = client.get("/api/v1/health/live")
        assert response.status_code == 200
        assert response.headers["X-Request-Id"]


def test_ready_names_dependency_failures(monkeypatch):
    monkeypatch.setattr("petmind.api.dependency_status", lambda: {
        "database": "ok", "redis": "unavailable", "storage": "ok",
    })
    with TestClient(app) as client:
        response = client.get("/api/v1/health/ready")
        assert response.status_code == 503
        assert response.json()["detail"]["dependencies"]["redis"] == "unavailable"


def test_internal_operational_endpoints_require_authentication():
    with TestClient(app) as client:
        assert client.get("/internal/v1/workers").status_code == 401
        assert client.get("/internal/v1/metrics").status_code == 401
        headers = {"X-Internal-Token": "test-internal-token"}
        assert client.get("/internal/v1/workers", headers=headers).status_code == 200
        metrics = client.get("/internal/v1/metrics", headers=headers)
        assert metrics.status_code == 200
        assert "petmind_http_requests_total" in metrics.text
