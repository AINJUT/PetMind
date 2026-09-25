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
