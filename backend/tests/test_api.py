import os
from pathlib import Path

os.environ["PETMIND_DATABASE_URL"] = "sqlite:///./petmind-test.db"
os.environ["PETMIND_INTERNAL_API_TOKEN"] = "test-internal-token"

from fastapi.testclient import TestClient

from petmind.database import Base, engine
from petmind.main import app


def auth(client):
    response = client.post("/api/v1/sessions/guest")
    assert response.status_code == 201
    token = response.json()["access_token"]
    return {"Authorization": "Bearer {}".format(token)}


def create_cat(client, headers, name="豆包"):
    response = client.post(
        "/api/v1/cats",
        headers=headers,
        json={
            "name": name,
            "sex": "male",
            "birth_date": "2023-04-12",
            "breed": "中华田园猫",
            "coat_color": "orange",
            "coat_length": "short",
            "neutered": True,
            "weight_kg": "4.50",
        },
    )
    assert response.status_code == 201
    return response.json()


def reserve_and_complete_media(client, headers, cat_id):
    response = client.post(
        "/api/v1/media/reservations",
        headers=headers,
        json={"cat_id": cat_id, "content_type": "image/jpeg", "byte_size": 2048},
    )
    assert response.status_code == 201
    media = response.json()
    assert media["usage_scope"] == "analysis_only"
    assert media["upload"]["status"] == "reserved"
    response = client.post(
        "/internal/v1/media/{}/complete".format(media["id"]),
        headers={"X-Internal-Token": "test-internal-token"},
        json={"sha256": "a" * 64},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "uploaded"
    return media


def setup_function():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)


def teardown_module():
    engine.dispose()
    Path("petmind-test.db").unlink(missing_ok=True)


def test_full_observation_flow_and_user_isolation():
    with TestClient(app) as client:
        headers = auth(client)
        other_headers = auth(client)
        cat = create_cat(client, headers)

        assert client.get("/api/v1/cats/{}".format(cat["id"]), headers=other_headers).status_code == 404
        media = reserve_and_complete_media(client, headers, cat["id"])

        request = {"cat_id": cat["id"], "media_id": media["id"], "client_request_id": "mobile-request-0001"}
        first = client.post("/api/v1/analyses", headers=headers, json=request)
        repeat = client.post("/api/v1/analyses", headers=headers, json=request)
        assert first.status_code == 202
        assert first.json()["status"] == "awaiting_provider"
        assert repeat.json()["id"] == first.json()["id"]

        result = client.post(
            "/internal/v1/analyses/{}/result".format(first.json()["id"]),
            headers={"X-Internal-Token": "test-internal-token"},
            json={
                "status": "succeeded",
                "quality_score": 94,
                "pain_score": "0.12",
                "risk_level": "low",
                "confidence": "0.91",
                "explanation": "观察到的五项面部状态整体变化较少。",
                "model_version": "future-model-1",
                "dataset_version": "future-data-1",
                "fgs": {
                    "ear_score": 0,
                    "orbital_score": 0,
                    "muzzle_score": 0,
                    "whisker_score": 0,
                    "head_score": 1,
                },
            },
        )
        assert result.status_code == 200
        assert result.json()["fgs"]["head_score"] == 1

        feedback = client.put(
            "/api/v1/analyses/{}/feedback".format(first.json()["id"]),
            headers=headers,
            json={"agreement": "agree", "vet_visit": "undisclosed"},
        )
        assert feedback.status_code == 200

        trend = client.get("/api/v1/cats/{}/trend?days=30".format(cat["id"]), headers=headers)
        assert trend.status_code == 200
        assert len(trend.json()["points"]) == 1
        assert trend.json()["baseline"]["status"] == "not_enabled"


def test_quality_gate_rejects_pain_conclusion_below_60():
    with TestClient(app) as client:
        headers = auth(client)
        cat = create_cat(client, headers)
        media = reserve_and_complete_media(client, headers, cat["id"])
        analysis = client.post(
            "/api/v1/analyses",
            headers=headers,
            json={"cat_id": cat["id"], "media_id": media["id"], "client_request_id": "mobile-request-0002"},
        ).json()
        response = client.post(
            "/internal/v1/analyses/{}/result".format(analysis["id"]),
            headers={"X-Internal-Token": "test-internal-token"},
            json={
                "status": "succeeded",
                "quality_score": 42,
                "pain_score": "0.80",
                "risk_level": "high",
                "confidence": "0.90",
                "model_version": "future-model-1",
                "dataset_version": "future-data-1",
                "fgs": {"ear_score": 2, "orbital_score": 2, "muzzle_score": 2, "whisker_score": 2, "head_score": 2},
            },
        )
        assert response.status_code == 422


def test_unable_result_has_no_fgs_or_pain_conclusion():
    with TestClient(app) as client:
        headers = auth(client)
        cat = create_cat(client, headers)
        media = reserve_and_complete_media(client, headers, cat["id"])
        analysis = client.post(
            "/api/v1/analyses",
            headers=headers,
            json={"cat_id": cat["id"], "media_id": media["id"], "client_request_id": "mobile-request-0003"},
        ).json()
        response = client.post(
            "/internal/v1/analyses/{}/result".format(analysis["id"]),
            headers={"X-Internal-Token": "test-internal-token"},
            json={
                "status": "unable",
                "quality_score": 42,
                "failure_code": "image_blurry",
                "explanation": "当前照片不足以进行可靠分析。",
                "model_version": "future-model-1",
                "dataset_version": "future-data-1",
            },
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["risk_level"] is None
        assert payload["pain_score"] is None
        assert payload["fgs"] is None


def test_delete_requires_confirmation_and_cascades_cat_data():
    with TestClient(app) as client:
        headers = auth(client)
        cat = create_cat(client, headers)
        reserve_and_complete_media(client, headers, cat["id"])
        assert client.delete("/api/v1/me", headers=headers).status_code == 400
        confirmed = dict(headers, **{"X-Confirm-Delete": "DELETE"})
        assert client.delete("/api/v1/me", headers=confirmed).status_code == 204
        assert client.get("/api/v1/cats", headers=headers).status_code == 401


def test_training_usage_requires_consent_and_revocation_downgrades_media():
    with TestClient(app) as client:
        headers = auth(client)
        cat = create_cat(client, headers)
        body = {
            "cat_id": cat["id"],
            "content_type": "image/jpeg",
            "byte_size": 2048,
            "usage_scope": "training_opt_in",
        }
        assert client.post("/api/v1/media/reservations", headers=headers, json=body).status_code == 409
        assert client.patch("/api/v1/me/consents", headers=headers, json={"training_consent": True}).status_code == 200
        media = client.post("/api/v1/media/reservations", headers=headers, json=body)
        assert media.status_code == 201
        assert media.json()["usage_scope"] == "training_opt_in"
        assert client.patch("/api/v1/me/consents", headers=headers, json={"training_consent": False}).status_code == 200
        refreshed = client.get("/api/v1/media/{}".format(media.json()["id"]), headers=headers)
        assert refreshed.status_code == 200
        assert refreshed.json()["usage_scope"] == "analysis_only"
