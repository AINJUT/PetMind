from pydantic import ValidationError
import pytest

from petmind.models import MediaAsset
from petmind.schemas import ProviderResultIn
from petmind.storage import LocalStorageProvider


def success_payload():
    return {
        "contract_version": "provider-result-v1",
        "status": "succeeded",
        "quality_score": 90,
        "quality_checks": {
            "face_present": True, "face_angle_ok": True, "blur_ok": True,
            "brightness_ok": True, "occlusion_ok": True, "eyes_visible": True,
            "ears_visible": True, "muzzle_visible": True, "in_distribution": True,
        },
        "pain_score": "0.1", "risk_level": "low", "confidence": "0.9",
        "model_version": "m1", "dataset_version": "d1",
        "provider_trace_id": "trace", "inference_ms": 10,
        "fgs": {"ear_score": 0, "orbital_score": 0, "muzzle_score": 0, "whisker_score": 0, "head_score": 0},
    }


def test_success_requires_all_quality_checks():
    payload = success_payload()
    del payload["quality_checks"]["face_angle_ok"]
    with pytest.raises(ValidationError):
        ProviderResultIn.model_validate(payload)


def test_failed_result_may_omit_quality_score():
    result = ProviderResultIn.model_validate({
        "contract_version": "provider-result-v1", "status": "failed",
        "failure_code": "provider_unavailable", "model_version": "m1",
        "dataset_version": "d1", "provider_trace_id": "trace", "inference_ms": 10,
    })
    assert result.quality_score is None


def test_provider_rejects_unstable_failure_code():
    with pytest.raises(ValidationError):
        ProviderResultIn.model_validate({
            "contract_version": "provider-result-v1", "status": "failed",
            "failure_code": "arbitrary_provider_message", "model_version": "m1",
            "dataset_version": "d1", "provider_trace_id": "trace", "inference_ms": 10,
        })


def test_local_download_does_not_expose_internal_token():
    media = MediaAsset(id="media-1", user_id="u", cat_id="c", object_key="x.jpg",
                       content_type="image/jpeg", byte_size=1, sha256="a" * 64)
    descriptor = LocalStorageProvider().download_descriptor(media)
    assert "X-Internal-Token" not in descriptor["headers"]
    assert "download_token=" in descriptor["url"]
    assert "expires=" in descriptor["url"]


@pytest.mark.parametrize("check", list(success_payload()["quality_checks"]))
def test_failed_quality_check_cannot_return_success(check):
    payload = success_payload()
    payload["quality_checks"][check] = False
    with pytest.raises(ValidationError, match="quality checks"):
        ProviderResultIn.model_validate(payload)


@pytest.mark.parametrize("value", [True, 1.5, "1"])
def test_fgs_requires_integer_observations(value):
    payload = success_payload()
    payload["fgs"]["ear_score"] = value
    with pytest.raises(ValidationError):
        ProviderResultIn.model_validate(payload)


@pytest.mark.parametrize("scores,total,action", [
    ([0, 0, 0, 0, 0], 0, "monitor"),
    ([1, 1, 1, 0, 0], 3, "monitor"),
    ([1, 1, 1, 1, 0], 4, "contact_vet"),
    ([2, 2, 2, 2, 2], 10, "contact_vet"),
])
def test_fgs_summary_uses_five_units_and_inclusive_threshold(scores, total, action):
    from petmind.schemas import FGSOut, summarize_fgs
    from decimal import Decimal
    fgs = FGSOut(**dict(zip(success_payload()["fgs"], scores)))
    summary = summarize_fgs(fgs)
    assert summary.total == total
    assert summary.normalized_score == Decimal(total) / 10
    assert summary.action == action
    assert summary.max_score == 10
    assert "健康" in summary.interpretation


def test_rejected_quality_callback_does_not_persist_conclusion(client_with_uploaded_media):
    client, headers, cat, media = client_with_uploaded_media
    analysis = client.post('/api/v1/analyses', headers=headers, json={
        'cat_id': cat['id'], 'media_id': media['id'], 'client_request_id': 'quality-gate-001',
    }).json()
    payload = success_payload()
    payload['quality_checks']['face_present'] = False
    response = client.post('/internal/v1/analyses/' + analysis['id'] + '/result',
                           headers={'X-Internal-Token': 'test-internal-token'}, json=payload)
    assert response.status_code == 422
    result = client.get('/api/v1/analyses/' + analysis['id'], headers=headers).json()
    assert result['status'] == 'queued'
    assert result['pain_score'] is None and result['fgs'] is None
    assert result['fgs_summary'] is None


def test_summary_is_withheld_for_simulation_and_historical_bad_quality():
    from datetime import datetime, timezone
    from petmind.schemas import AnalysisOut
    fields = {name: None for name, field in AnalysisOut.model_fields.items() if field.is_required()}
    fields.update(success_payload())
    fields.update(id='one', cat_id='cat', media_id='media', client_request_id='req',
                  provider='test', attempt_count=1, simulated=False,
                  created_at=datetime.now(timezone.utc))
    assert AnalysisOut.model_validate(fields).fgs_summary.total == 0
    fields['simulated'] = True
    assert AnalysisOut.model_validate(fields).fgs_summary is None
    fields['simulated'] = False
    fields['quality_checks']['eyes_visible'] = False
    assert AnalysisOut.model_validate(fields).fgs_summary is None
