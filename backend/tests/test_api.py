import os
import hashlib
import hmac
import json
import time
from pathlib import Path
from image_data import TEST_JPEG

os.environ["PETMIND_DATABASE_URL"] = "sqlite:///./petmind-test.db"
os.environ["PETMIND_INTERNAL_API_TOKEN"] = "test-internal-token"
os.environ["PETMIND_LOCAL_STORAGE_ROOT"] = "./petmind-test-media"
os.environ["PETMIND_AUTH_RATE_LIMIT_PER_MINUTE"] = "1000"
os.environ["PETMIND_ANALYSIS_RATE_LIMIT_PER_MINUTE"] = "1000"

from fastapi.testclient import TestClient

from petmind.database import Base, engine
from petmind.main import app
from petmind.worker import process_next_job

QUALITY_CHECKS = {
    "face_present": True, "face_angle_ok": True, "blur_ok": True,
    "brightness_ok": True, "occlusion_ok": True, "eyes_visible": True,
    "ears_visible": True, "muzzle_visible": True, "in_distribution": True,
}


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
    content = TEST_JPEG
    digest = hashlib.sha256(content).hexdigest()
    response = client.post(
        "/api/v1/media/reservations",
        headers=headers,
        json={"cat_id": cat_id, "content_type": "image/jpeg", "byte_size": len(content), "sha256": digest,
              "consent_granted": True, "policy_version": "P0-2026-09", "consent_source": "web"},
    )
    assert response.status_code == 201
    media = response.json()
    assert media["usage_scope"] == "analysis_only"
    assert media["upload"]["status"] == "ready"
    response = client.put(media["upload"]["url"], headers={"Content-Type": "image/jpeg"}, content=content)
    assert response.status_code == 200
    assert response.json()["status"] == "uploaded"
    return media


def setup_function():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)


def teardown_module():
    engine.dispose()
    Path("petmind-test.db").unlink(missing_ok=True)
    storage = Path("petmind-test-media")
    if storage.exists():
        for item in sorted(storage.rglob("*"), reverse=True):
            if item.is_file():
                item.unlink()
            elif item.is_dir():
                item.rmdir()
        storage.rmdir()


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
        assert first.json()["status"] == "queued"
        assert repeat.json()["id"] == first.json()["id"]

        result = client.post(
            "/internal/v1/analyses/{}/result".format(first.json()["id"]),
            headers={"X-Internal-Token": "test-internal-token"},
            json={
                "contract_version": "provider-result-v1",
                "status": "succeeded",
                "quality_score": 94,
                "pain_score": "0.12",
                "risk_level": "low",
                "confidence": "0.91",
                "explanation": "观察到的五项面部状态整体变化较少。",
                "model_version": "future-model-1",
                "dataset_version": "future-data-1",
                "provider_trace_id": "trace-0001",
                "inference_ms": 125,
                "quality_checks": QUALITY_CHECKS,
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
        assert result.json()["fgs_summary"]["total"] == 1
        assert result.json()["fgs_summary"]["normalized_score"] == "0.1"
        assert result.json()["fgs_summary"]["action"] == "monitor"

        feedback = client.put(
            "/api/v1/analyses/{}/feedback".format(first.json()["id"]),
            headers=headers,
            json={"agreement": "agree", "vet_visit": "undisclosed"},
        )
        assert feedback.status_code == 200

        trend = client.get("/api/v1/cats/{}/trend?days=30".format(cat["id"]), headers=headers)
        assert trend.status_code == 200
        assert len(trend.json()["points"]) == 1
        assert trend.json()["baseline"]["status"] == "collecting"


def test_analysis_cursor_paginates_same_timestamp_without_skipping():
    from petmind.database import SessionLocal
    from petmind.models import Analysis, utcnow

    with TestClient(app) as client:
        headers = auth(client)
        cat = create_cat(client, headers)
        created = []
        for index in range(3):
            media = reserve_and_complete_media(client, headers, cat["id"])
            response = client.post("/api/v1/analyses", headers=headers, json={
                "cat_id": cat["id"], "media_id": media["id"],
                "client_request_id": "cursor-{}".format(index),
            })
            assert response.status_code == 202
            created.append(response.json()["id"])
        with SessionLocal() as db:
            timestamp = utcnow()
            for analysis_id in created:
                db.get(Analysis, analysis_id).created_at = timestamp
            db.commit()
        first = client.get("/api/v1/analyses?cat_id={}&limit=2".format(cat["id"]), headers=headers).json()
        assert first["next_cursor"]
        second = client.get("/api/v1/analyses", headers=headers, params={
            "cat_id": cat["id"], "limit": 2, "cursor": first["next_cursor"],
        }).json()
        found = [item["id"] for item in first["items"] + second["items"]]
        assert found == sorted(created, reverse=True)
        assert second["next_cursor"] is None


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
                "contract_version": "provider-result-v1",
                "status": "succeeded",
                "quality_score": 42,
                "pain_score": "0.80",
                "risk_level": "high",
                "confidence": "0.90",
                "model_version": "future-model-1",
                "dataset_version": "future-data-1",
                "provider_trace_id": "trace-0002",
                "inference_ms": 125,
                "quality_checks": QUALITY_CHECKS,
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
                "contract_version": "provider-result-v1",
                "status": "unable",
                "quality_score": 42,
                "failure_code": "image_blurry",
                "explanation": "当前照片不足以进行可靠分析。",
                "model_version": "future-model-1",
                "dataset_version": "future-data-1",
                "provider_trace_id": "trace-0003",
                "inference_ms": 125,
            },
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["risk_level"] == "unable"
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
            "sha256": "b" * 64,
            "usage_scope": "training_opt_in",
            "consent_granted": True,
            "policy_version": "P0-2026-09",
            "consent_source": "web",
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


def test_register_login_refresh_logout_and_guest_upgrade():
    with TestClient(app) as client:
        registered = client.post("/api/v1/auth/register", json={"email": "Owner@Example.com", "password": "correct-horse"})
        assert registered.status_code == 201
        assert registered.json()["email"] == "owner@example.com"
        assert registered.json()["user_kind"] == "registered"

        login = client.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": "correct-horse"})
        assert login.status_code == 200
        refreshed = client.post("/api/v1/sessions/refresh", json={"refresh_token": login.json()["refresh_token"]})
        assert refreshed.status_code == 200
        assert refreshed.json()["access_token"] != login.json()["access_token"]

        active_headers = {"Authorization": "Bearer {}".format(refreshed.json()["access_token"])}
        assert client.get("/api/v1/sessions", headers=active_headers).status_code == 200
        assert client.delete("/api/v1/sessions/current", headers=active_headers).status_code == 204
        assert client.get("/api/v1/cats", headers=active_headers).status_code == 401

        guest = client.post("/api/v1/sessions/guest").json()
        guest_headers = {"Authorization": "Bearer {}".format(guest["access_token"])}
        cat = create_cat(client, guest_headers, "游客猫咪")
        upgraded = client.post(
            "/api/v1/auth/upgrade",
            headers=guest_headers,
            json={"email": "guest@example.com", "password": "upgrade-pass"},
        )
        assert upgraded.status_code == 201
        upgraded_headers = {"Authorization": "Bearer {}".format(upgraded.json()["access_token"])}
        cats = client.get("/api/v1/cats", headers=upgraded_headers).json()
        assert cats[0]["id"] == cat["id"]


def test_demo_worker_completes_queue_and_home_history_close_the_loop():
    with TestClient(app) as client:
        headers = auth(client)
        cat = create_cat(client, headers)
        media = reserve_and_complete_media(client, headers, cat["id"])
        queued = client.post(
            "/api/v1/analyses",
            headers=headers,
            json={
                "cat_id": cat["id"],
                "media_id": media["id"],
                "client_request_id": "demo-worker-request",
                "demo_scenario": "medium",
            },
        )
        assert queued.status_code == 202
        assert queued.json()["status"] == "queued"
        assert process_next_job() is True

        completed = client.get("/api/v1/analyses/{}".format(queued.json()["id"]), headers=headers)
        assert completed.status_code == 200
        assert completed.json()["status"] == "succeeded"
        assert completed.json()["simulated"] is True
        assert completed.json()["risk_level"] == "medium"
        trend = client.get("/api/v1/cats/{}/trend?days=30".format(cat["id"]), headers=headers)
        assert trend.status_code == 200
        assert trend.json()["points"] == []

        history = client.get("/api/v1/analyses?cat_id={}&limit=1".format(cat["id"]), headers=headers)
        assert history.status_code == 200
        assert history.json()["items"][0]["id"] == queued.json()["id"]
        summary = client.get("/api/v1/cats/{}/home-summary".format(cat["id"]), headers=headers)
        assert summary.status_code == 200
        assert summary.json()["observed_today"] is True
        assert summary.json()["total_observations"] == 1


def test_media_upload_token_and_cross_user_permissions():
    with TestClient(app) as client:
        owner = auth(client)
        other = auth(client)
        cat = create_cat(client, owner)
        content = TEST_JPEG
        digest = hashlib.sha256(content).hexdigest()
        media = client.post(
            "/api/v1/media/reservations",
            headers=owner,
            json={"cat_id": cat["id"], "content_type": "image/jpeg", "byte_size": len(content), "sha256": digest,
                  "consent_granted": True, "policy_version": "P0-2026-09", "consent_source": "web"},
        ).json()
        assert client.get("/api/v1/media/{}".format(media["id"]), headers=other).status_code == 404
        uploaded = client.put(media["upload"]["url"], headers={"Content-Type": "image/jpeg"}, content=content)
        assert uploaded.status_code == 200
        assert client.put(media["upload"]["url"], headers={"Content-Type": "image/jpeg"}, content=content).status_code == 404


def test_provider_input_signed_callback_and_delivery_idempotency():
    with TestClient(app) as client:
        headers = auth(client)
        cat = create_cat(client, headers)
        media = reserve_and_complete_media(client, headers, cat["id"])
        analysis = client.post(
            "/api/v1/analyses",
            headers=headers,
            json={"cat_id": cat["id"], "media_id": media["id"], "client_request_id": "signed-provider-request"},
        ).json()

        provider_input = client.get(
            "/internal/v1/analyses/{}/input".format(analysis["id"]),
            headers={"X-Internal-Token": "test-internal-token"},
        )
        assert provider_input.status_code == 200
        assert provider_input.json()["contract_version"] == "provider-input-v1"
        assert provider_input.json()["media"]["sha256"]
        assert provider_input.json()["media"]["download"]["url"]
        assert "object_key" not in provider_input.json()["media"]

        payload = {
            "contract_version": "provider-result-v1",
            "status": "unable",
            "quality_score": 35,
            "failure_code": "face_not_present",
            "quality_checks": {
                "face_present": False, "face_angle_ok": False, "blur_ok": True,
                "brightness_ok": True, "occlusion_ok": True, "eyes_visible": False,
                "ears_visible": False, "muzzle_visible": False, "in_distribution": True,
            },
            "explanation": "未检测到可用猫脸。",
            "model_version": "future-model-2",
            "dataset_version": "future-data-2",
            "provider_trace_id": "provider-trace-1",
            "inference_ms": 88,
        }
        raw = json.dumps(payload, separators=(",", ":")).encode()
        timestamp = str(int(time.time()))
        delivery = "delivery-0001"
        signed = "{}.{}.".format(timestamp, delivery).encode() + raw
        signature = "v1=" + hmac.new(
            b"development-provider-callback-secret", signed, hashlib.sha256
        ).hexdigest()
        callback_headers = {
            "Content-Type": "application/json",
            "X-Provider-Id": "reserved",
            "X-Provider-Key-Id": "current",
            "X-Provider-Timestamp": timestamp,
            "X-Provider-Delivery": delivery,
            "X-Provider-Signature": signature,
        }
        first = client.post(
            "/internal/v1/analyses/{}/result".format(analysis["id"]),
            headers=callback_headers,
            content=raw,
        )
        repeat = client.post(
            "/internal/v1/analyses/{}/result".format(analysis["id"]),
            headers=callback_headers,
            content=raw,
        )
        assert first.status_code == 200
        assert repeat.status_code == 200
        assert first.json()["provider_trace_id"] == "provider-trace-1"

        tampered = raw.replace(b"35", b"36", 1)
        tampered_signed = "{}.{}.".format(timestamp, delivery).encode() + tampered
        tampered_headers = dict(callback_headers)
        tampered_headers["X-Provider-Signature"] = "v1=" + hmac.new(
            b"development-provider-callback-secret", tampered_signed, hashlib.sha256
        ).hexdigest()
        reused = client.post(
            "/internal/v1/analyses/{}/result".format(analysis["id"]),
            headers=tampered_headers,
            content=tampered,
        )
        assert reused.status_code == 409
