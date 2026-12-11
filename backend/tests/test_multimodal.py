import json
import httpx
import pytest
from pydantic import ValidationError


def report(head=None):
    return {"awake_state":"awake", "head_context_visible":head is not None, "face_detection":{"boxes":[[100,100,900,900]]},"image_usable": True, "summary": "双眼略收窄，需结合日常状态观察。",
        "units": {name: {"score": head if name == "head" else 0,
            "evidence": "肩部被遮挡" if name == "head" and head is None else "可见轮廓自然",
            "unscorable_reason": "肩线不清晰" if name == "head" and head is None else None}
            for name in ("ears", "eyes", "muzzle", "whiskers", "head")},
        "next_steps": ["留意食欲和活动变化"], "limitations": ["单张照片仅供参考"]}


def settings():
    from petmind.config import Settings
    return Settings(_env_file=None, analysis_provider="multimodal", multimodal_api_key="test-key",
                    multimodal_model="test-vision", rate_limit_backend="memory")


def test_partial_report_preserves_unknown_and_rejects_invalid_scores():
    from petmind.observation import ObservationReport
    assert ObservationReport.model_validate(report()).reference_total == 0
    assert ObservationReport.model_validate(report(0)).reference_total == 0
    invalid = report()
    invalid["units"]["head"]["score"] = True
    with pytest.raises(ValidationError):
        ObservationReport.model_validate(invalid)
    invalid = report()
    invalid["units"]["head"]["unscorable_reason"] = None
    with pytest.raises(ValidationError):
        ObservationReport.model_validate(invalid)
    invalid = report(0)
    invalid["image_usable"] = False
    with pytest.raises(ValidationError):
        ObservationReport.model_validate(invalid)


def test_responses_transport_sends_image_and_strict_schema():
    from image_data import TEST_JPEG
    from petmind.ai.multimodal import MultimodalProvider
    def handle(request):
        body = json.loads(request.content)
        assert request.headers["authorization"] == "Bearer test-key"
        assert body["store"] is False
        assert body["text"]["format"]["strict"] is True
        assert body["input"][0]["content"][1]["image_url"].startswith("data:image/jpeg;base64,")
        assert "reference_total" not in body["text"]["format"]["schema"]["properties"]
        return httpx.Response(200, json={"id": "resp-test", "status": "completed", "model": "test-vision",
            "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(report())}]}]})
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result = MultimodalProvider(settings(), client).analyze(TEST_JPEG, "image/jpeg")
    assert result.report.units.head.score is None
    assert result.response_id == "resp-test"


@pytest.mark.parametrize("status,code,retryable", [(401,"provider_auth_failed",False),(429,"provider_unavailable",True),(500,"provider_unavailable",True)])
def test_http_errors_are_sanitized(status, code, retryable):
    from image_data import TEST_JPEG
    from petmind.ai.multimodal import MultimodalProvider
    from petmind.ai.provider import ProviderDispatchError
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(status, text="SECRET"))) as client:
        with pytest.raises(ProviderDispatchError) as exc:
            MultimodalProvider(settings(), client).analyze(TEST_JPEG, "image/jpeg")
    assert str(exc.value) == code
    assert exc.value.retryable is retryable


def test_worker_persists_partial_observation_without_fabricated_pain(client_with_uploaded_media, monkeypatch):
    from petmind.ai.multimodal import MultimodalResult, MultimodalProvider
    from petmind.observation import ObservationReport
    from petmind.worker import process_next_job
    client, headers, cat, media = client_with_uploaded_media
    monkeypatch.setattr("petmind.worker.get_settings", settings)
    monkeypatch.setattr(MultimodalProvider, "analyze", lambda *a: MultimodalResult(
        report=ObservationReport.model_validate(report()), response_id="resp-test", model="test-vision", inference_ms=10))
    created = client.post("/api/v1/analyses", headers=headers, json={
        "cat_id": cat["id"], "media_id": media["id"], "client_request_id": "multimodal-partial"}).json()
    from petmind.database import SessionLocal
    from petmind.models import AnalysisConsent
    from sqlalchemy import select
    with SessionLocal() as db:
        consent = db.scalar(select(AnalysisConsent).where(AnalysisConsent.analysis_id == created["id"]))
        consent.policy_version = "vision-external-v1"
        db.commit()
    assert process_next_job()
    result = client.get("/api/v1/analyses/"+created["id"], headers=headers).json()
    assert result["status"] == "succeeded"
    assert result["observation"]["units"]["head"]["score"] is None
    assert result["observation_summary"]["total"] == 0
    assert result["observation_summary"]["scorable_count"] == 4
    assert result["pain_score"] is None and result["confidence"] is None and result["fgs"] is None
    assert result["fgs_summary"] is None

    trend = client.get("/api/v1/cats/"+cat["id"]+"/trend", headers=headers)
    assert trend.status_code == 200 and trend.json()["points"] == []


@pytest.mark.parametrize("body,code", [
    ({"status": "incomplete"}, "provider_incomplete"),
    ({"status": "completed", "output": [{"type":"message", "content":[{"type":"refusal"}]}]}, "provider_refused"),
    ({"status": "completed", "output": [{"type":"message", "content":[{"type":"output_text","text":"{}"}]}]}, "provider_contract_invalid"),
])
def test_bad_responses_do_not_become_observations(body, code):
    from image_data import TEST_JPEG
    from petmind.ai.multimodal import MultimodalProvider
    from petmind.ai.provider import ProviderDispatchError
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body))) as client:
        with pytest.raises(ProviderDispatchError, match=code):
            MultimodalProvider(settings(), client).analyze(TEST_JPEG, "image/jpeg")


def test_missing_config_never_sends_image():
    from petmind.config import Settings
    from petmind.ai.multimodal import MultimodalProvider
    from petmind.ai.provider import ProviderDispatchError
    from image_data import TEST_JPEG
    def fail(request):
        pytest.fail("network must not be called")
    with httpx.Client(transport=httpx.MockTransport(fail)) as client:
        with pytest.raises(ProviderDispatchError, match="provider_not_configured"):
            MultimodalProvider(Settings(_env_file=None), client).analyze(TEST_JPEG, "image/jpeg")


def test_api_requires_external_consent_and_reports_configuration(client_with_uploaded_media, monkeypatch):
    client, headers, cat, media = client_with_uploaded_media
    monkeypatch.setattr("petmind.services.get_settings", settings)
    monkeypatch.setattr("petmind.api.get_settings", settings)
    response = client.post("/api/v1/analyses", headers=headers, json={
        "cat_id": cat["id"], "media_id": media["id"], "client_request_id": "consent-required"})
    assert response.status_code == 409
    assert "external" in response.json()["detail"]
    capability = client.get("/api/v1/capabilities").json()
    assert capability["provider"] == "multimodal"
    assert capability["face_analysis"]["observation"]["configured"] is True
    assert "test-key" not in str(capability)


def test_old_queued_job_not_sent_to_external_service(client_with_uploaded_media, monkeypatch):
    from petmind.ai.multimodal import MultimodalProvider
    from petmind.worker import process_next_job
    client, headers, cat, media = client_with_uploaded_media
    created = client.post("/api/v1/analyses", headers=headers, json={
        "cat_id": cat["id"], "media_id": media["id"], "client_request_id": "old-queued"}).json()
    monkeypatch.setattr("petmind.worker.get_settings", settings)
    monkeypatch.setattr(MultimodalProvider, "analyze", lambda *a: pytest.fail("old consent must not send"))
    assert process_next_job()
    result = client.get("/api/v1/analyses/"+created["id"], headers=headers).json()
    assert result["failure_code"] == "external_consent_required"
    assert result["observation"] is None


def test_late_result_does_not_overwrite_replacement_lease(client_with_uploaded_media, monkeypatch):
    from petmind.ai.multimodal import MultimodalResult, MultimodalProvider
    from petmind.observation import ObservationReport
    from petmind.worker import process_next_job
    from petmind.database import SessionLocal
    from petmind.models import Analysis, AnalysisConsent
    from sqlalchemy import select
    client, headers, cat, media = client_with_uploaded_media
    created = client.post("/api/v1/analyses", headers=headers, json={
        "cat_id": cat["id"], "media_id": media["id"], "client_request_id": "late-vision-result"}).json()
    with SessionLocal() as db:
        db.scalar(select(AnalysisConsent).where(AnalysisConsent.analysis_id == created["id"])).policy_version = "vision-external-v1"
        db.commit()
    def replace_lease(*args):
        with SessionLocal() as db:
            db.get(Analysis, created["id"]).lease_owner = "replacement"
            db.commit()
        return MultimodalResult(ObservationReport.model_validate(report(0)), "resp-late", "test-vision", 1)
    monkeypatch.setattr("petmind.worker.get_settings", settings)
    monkeypatch.setattr(MultimodalProvider, "analyze", replace_lease)
    assert process_next_job()
    with SessionLocal() as db:
        job = db.get(Analysis, created["id"])
        assert job.lease_owner == "replacement"
        assert job.observation is None


def test_committed_schema_matches_validation_model():
    import sys
    if sys.version_info < (3, 10):
        pytest.skip("Pydantic schema generation needs newer Python in this environment")
    from pathlib import Path
    from petmind.observation import VisionObservationResponse
    schema = Path(__file__).parents[1]/"petmind/ai/observation.schema.json"
    assert json.loads(schema.read_text()) == VisionObservationResponse.model_json_schema()


def test_full_upload_queue_transport_readback(client_with_uploaded_media, monkeypatch):
    import hashlib
    from image_data import TEST_JPEG
    from petmind.ai.multimodal import MultimodalProvider
    from petmind.worker import process_next_job
    client, headers, cat, _ = client_with_uploaded_media
    for module in ("petmind.services", "petmind.api", "petmind.worker"):
        monkeypatch.setattr(module+".get_settings", settings)
    media = client.post("/api/v1/media/reservations", headers=headers, json={
        "cat_id":cat["id"], "content_type":"image/jpeg", "byte_size":len(TEST_JPEG),
        "sha256":hashlib.sha256(TEST_JPEG).hexdigest(), "consent_granted":True,
        "policy_version":"vision-external-v1", "consent_source":"web"}).json()
    client.put(media["upload"]["url"],headers={"Content-Type":"image/jpeg"},content=TEST_JPEG)
    created = client.post("/api/v1/analyses",headers=headers,json={
        "cat_id":cat["id"],"media_id":media["id"],"client_request_id":"full-vision-path"})
    assert created.status_code == 202
    payload = report(0)
    payload["units"]["ears"]["score"] = 2
    payload["units"]["eyes"]["score"] = 2
    transport = httpx.MockTransport(lambda req: httpx.Response(200,json={
        "id":"resp-e2e","status":"completed","model":"test-vision",
        "output":[{"type":"message","content":[{"type":"output_text","text":json.dumps(payload)}]}]}))
    with httpx.Client(transport=transport) as remote:
        monkeypatch.setattr("petmind.multimodal_worker.MultimodalProvider", lambda config: MultimodalProvider(config, remote))
        assert process_next_job()
    result = client.get("/api/v1/analyses/"+created.json()["id"],headers=headers).json()
    assert result["observation_summary"]["total"] == 4
    assert result["observation_summary"]["action"] == "contact_vet"
    assert result["pain_score"] is None
    history = client.get("/api/v1/analyses",headers=headers).json()
    assert history["items"][0]["observation"]["summary"] == payload["summary"]
    assert history["items"][0]["observation"]["localization"]["box"] is not None
    home = client.get("/api/v1/cats/"+cat["id"]+"/home-summary",headers=headers)
    assert home.status_code == 200
    assert home.json()["latest_analysis"]["observation_summary"]["total"] == 4

@pytest.mark.parametrize('field,value',[('evidence','   '),('unscorable_reason','   ')])
def test_empty_evidence_or_missing_reason_is_not_a_valid_observation(field,value):
 from petmind.observation import ObservationReport
 d=report();d['units']['head'][field]=value
 with pytest.raises(ValidationError):ObservationReport.model_validate(d)


def test_openai_key_is_used_only_for_official_endpoint(monkeypatch):
    from petmind.config import Settings

    monkeypatch.delenv("PETMIND_OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    options = dict(_env_file=None, multimodal_api_key="test-other-key")
    official = Settings(**options, multimodal_base_url="https://api.openai.com/v1")
    other = Settings(**options, multimodal_base_url="https://api.deepseek.com")
    assert official.multimodal_request_key.get_secret_value() == "test-openai-key"
    assert other.multimodal_request_key.get_secret_value() == "test-other-key"
