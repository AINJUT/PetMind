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


def test_metrics_use_route_templates_instead_of_raw_ids():
    with TestClient(app) as client:
        client.get("/api/v1/analyses/11111111-2222-3333-4444-555555555555")
        client.get("/api/v1/nonexistent-random-path-xyz")
        metrics = client.get("/internal/v1/metrics", headers={"X-Internal-Token": "test-internal-token"})
        assert metrics.status_code == 200
        assert "11111111-2222-3333-4444-555555555555" not in metrics.text
        assert "nonexistent-random-path-xyz" not in metrics.text
        assert 'path="/api/v1/analyses/{analysis_id}"' in metrics.text
        assert 'path="unmatched"' in metrics.text


def test_capabilities_reports_current_multimodal_prompt_version(monkeypatch):
    from petmind.ai.multimodal import PROMPT_VERSION
    from petmind.config import Settings

    monkeypatch.setattr(
        "petmind.api.get_settings",
        lambda: Settings(_env_file=None, analysis_provider="multimodal", multimodal_api_key="k", multimodal_model="m"),
    )
    with TestClient(app) as client:
        response = client.get("/api/v1/capabilities")
        assert response.status_code == 200
        assert response.json()["face_analysis"]["contract"] == PROMPT_VERSION
