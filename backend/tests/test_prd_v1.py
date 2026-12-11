"""PRD V1 contract coverage for the Wave 1 backend completion."""

from decimal import Decimal
from datetime import timedelta
from io import BytesIO
import hashlib

from fastapi.testclient import TestClient
from PIL import Image

from image_data import TEST_JPEG
from petmind.database import Base, SessionLocal, engine
from petmind.main import app
from petmind.models import Analysis, utcnow
from petmind.schemas import TELEMETRY_EVENT_NAMES


QUALITY = {
    "face_present": True, "face_angle": True, "blur": True, "brightness": True,
    "occlusion": True, "eyes_visible": True, "ears_visible": True, "muzzle_visible": True,
}


def setup_function():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)


def auth(client):
    tokens = client.post("/api/v1/sessions/guest").json()
    return {"Authorization": "Bearer {}".format(tokens["access_token"])}


def cat(client, headers, **overrides):
    payload = {"name": "团子", "sex": "female", "birth_date": "2023-05-01"}
    payload.update(overrides)
    response = client.post("/api/v1/cats", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def media(client, headers, cat_id, raw=TEST_JPEG):
    reservation = client.post("/api/v1/media/reservations", headers=headers, json={
        "cat_id": cat_id, "content_type": "image/jpeg", "byte_size": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(), "consent_granted": True,
        "policy_version": "P0-2026-09", "consent_source": "web",
    })
    assert reservation.status_code == 201, reservation.text
    reserved = reservation.json()
    uploaded = client.put(reserved["upload"]["url"], headers={"Content-Type": "image/jpeg"}, content=raw)
    assert uploaded.status_code == 200, uploaded.text
    return reserved


def completed_analysis(client, headers, cat_id, request_id, pain="0.10"):
    asset = media(client, headers, cat_id)
    created = client.post("/api/v1/analyses", headers=headers, json={
        "cat_id": cat_id, "media_id": asset["id"], "client_request_id": request_id,
    })
    assert created.status_code == 202, created.text
    analysis = created.json()
    result = client.post("/internal/v1/analyses/{}/result".format(analysis["id"]), headers={
        "X-Internal-Token": "test-internal-token",
    }, json={
        "contract_version": "provider-result-v1", "status": "succeeded", "quality_score": 93,
        "pain_score": pain, "risk_level": "low", "confidence": "0.88", "quality_checks": QUALITY,
        "model_version": "test-fgs-v1", "dataset_version": "test-data-v1", "provider_trace_id": request_id,
        "inference_ms": 3,
        "fgs": {"ear_score": 0, "orbital_score": 1, "muzzle_score": 0, "whisker_score": 0, "head_score": 0},
    })
    assert result.status_code == 200, result.text
    return result.json()


def dark_jpeg():
    buffer = BytesIO()
    Image.new("RGB", (100, 100), "black").save(buffer, format="JPEG")
    return buffer.getvalue()


def test_prd_profile_quality_gate_and_unable_result_contract():
    with TestClient(app) as client:
        headers = auth(client)
        profile = cat(client, headers, birth_date=None, age_months=26, breed="中华田园猫", coat_color="橘白",
                      coat_length="short", neutered=True, weight_kg="4.25", chronic_conditions="无", recent_surgery=True)
        assert profile["age_months"] == 26
        assert profile["birth_date"] is None
        assert profile["recent_surgery"] == "有"
        assert client.patch("/api/v1/cats/{}".format(profile["id"]), headers=headers,
                            json={"birth_date": None, "age_months": None}).status_code == 422

        accepted = client.post("/api/v1/media/quality-check", headers={**headers, "Content-Type": "image/jpeg"}, content=TEST_JPEG)
        assert accepted.status_code == 200
        gate = accepted.json()
        assert 0 <= gate["quality_score"] <= 100 and set(gate["quality_checks"]) == set(QUALITY)
        assert gate["tier"] == "pass"

        dark = dark_jpeg()
        rejected = client.post("/api/v1/media/quality-check", headers={**headers, "Content-Type": "image/jpeg"}, content=dark)
        assert rejected.status_code == 200
        assert rejected.json()["quality_score"] < 60
        assert rejected.json()["tier"] == "reject"
        asset = media(client, headers, profile["id"], dark)
        terminal = client.post("/api/v1/analyses", headers=headers, json={
            "cat_id": profile["id"], "media_id": asset["id"], "client_request_id": "quality-reject-0001",
        })
        assert terminal.status_code == 202
        unable = terminal.json()
        assert unable["status"] == "unable" and unable["risk_level"] == "unable"
        assert unable["pain_score"] is None and unable["confidence"] is None and unable["fgs"] is None
        assert "medical_disclaimer" in unable


def test_prd_fgs_feedback_home_and_baseline_trends():
    with TestClient(app) as client:
        headers = auth(client)
        owner_cat = cat(client, headers)
        first = completed_analysis(client, headers, owner_cat["id"], "baseline-observation-00", "0.10")
        assert set(first["fgs"]["units"]) == {"ear", "orbital", "muzzle", "whisker", "head"}
        assert first["fgs"]["units"]["orbital"]["status"] == "轻度异常"
        assert first["medical_disclaimer"]
        feedback = client.put("/api/v1/analyses/{}/feedback".format(first["id"]), headers=headers, json={
            "agreement": "unsure", "vet_visit": "skip", "note": "继续观察",
        })
        assert feedback.status_code == 200
        detail = client.get("/api/v1/analyses/{}".format(first["id"]), headers=headers).json()
        assert detail["feedback"]["agreement"] == "unsure" and detail["feedback"]["vet_visit"] == "skip"

        for index in range(1, 10):
            completed_analysis(client, headers, owner_cat["id"], "baseline-observation-{:02d}".format(index), "0.20" if index == 9 else "0.10")
        collecting_or_ready = client.get("/api/v1/cats/{}/trends?days=30".format(owner_cat["id"]), headers=headers)
        assert collecting_or_ready.status_code == 200
        baseline = collecting_or_ready.json()["baseline"]
        assert baseline["ready"] is True and baseline["valid_low_risk_count"] == 10
        assert baseline["status"] == "elevated" and Decimal(baseline["deviation_delta"]) == Decimal("0.09")

        another = cat(client, headers, name="豆沙")
        home = client.get("/api/v1/home-summary", headers=headers)
        assert home.status_code == 200
        items = {item["cat_id"]: item for item in home.json()["cats"]}
        assert items[owner_cat["id"]]["cat"]["name"] == "团子"
        assert items[owner_cat["id"]]["observed_today"] is True
        assert items[owner_cat["id"]]["today_risk_level"] == "low"
        assert items[owner_cat["id"]]["recent_7d_points"]
        assert items[another["id"]]["observed_today"] is False


def test_all_time_trend_includes_records_older_than_ninety_days():
    """The 记录 "全部" range must change the chart query, not only the list filter."""
    with TestClient(app) as client:
        headers = auth(client)
        owner_cat = cat(client, headers)
        old = completed_analysis(client, headers, owner_cat["id"], "all-history-old", "0.10")
        recent = completed_analysis(client, headers, owner_cat["id"], "all-history-recent", "0.20")
        with SessionLocal() as db:
            db.get(Analysis, old["id"]).created_at = utcnow() - timedelta(days=120)
            db.commit()

        ninety_days = client.get(f"/api/v1/cats/{owner_cat['id']}/trends?days=90", headers=headers)
        assert ninety_days.status_code == 200
        assert [point["analysis_id"] for point in ninety_days.json()["points"]] == [recent["id"]]

        all_time = client.get(f"/api/v1/cats/{owner_cat['id']}/trends?days=0", headers=headers)
        assert all_time.status_code == 200
        assert all_time.json()["days"] == 0
        assert [point["analysis_id"] for point in all_time.json()["points"]] == [old["id"], recent["id"]]
        assert client.get(f"/api/v1/cats/{owner_cat['id']}/trends?days=1", headers=headers).status_code == 422


def test_prd_telemetry_north_star_and_privacy_deletion():
    with TestClient(app) as client:
        headers = auth(client)
        owner_cat = cat(client, headers)
        observation = completed_analysis(client, headers, owner_cat["id"], "telemetry-observation", "0.11")
        for name in TELEMETRY_EVENT_NAMES:
            event = client.post("/api/v1/events", headers=headers, json={
                "event_name": name, "cat_id": owner_cat["id"], "analysis_id": observation["id"],
                "metadata": {"source": "contract-test"},
            })
            assert event.status_code == 201, event.text
        summary = client.get("/api/v1/events/summary", headers=headers)
        assert summary.status_code == 200
        assert set(summary.json()["counts"]) == set(TELEMETRY_EVENT_NAMES)
        assert all(value == 1 for value in summary.json()["counts"].values())
        assert summary.json()["weekly_valid_health_observations"] == 1

        assert client.delete("/api/v1/analyses/{}".format(observation["id"]), headers=headers).status_code == 204
        assert client.delete("/api/v1/cats/{}".format(owner_cat["id"]), headers=headers).status_code == 204
        assert client.get("/api/v1/cats/{}".format(owner_cat["id"]), headers=headers).status_code == 404
        assert client.delete("/api/v1/me", headers={**headers, "X-Confirm-Delete": "DELETE"}).status_code == 204
        assert client.get("/api/v1/cats", headers=headers).status_code == 401
