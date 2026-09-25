import json
from dataclasses import dataclass
from typing import Dict, Optional, Protocol
from urllib import request
from urllib.error import HTTPError, URLError

from ..config import get_settings


@dataclass(frozen=True)
class AnalysisDispatch:
    provider: str
    provider_job_id: Optional[str]
    accepted: bool


class ProviderDispatchError(RuntimeError):
    def __init__(self, code: str, retryable: bool):
        super().__init__(code)
        self.code = code
        self.retryable = retryable


class AnalysisProvider(Protocol):
    """Boundary for a future face/quality/FGS model service."""

    def dispatch(self, *, analysis_id: str, object_key: str) -> AnalysisDispatch:
        ...


class ReservedAnalysisProvider:
    """Keeps the workflow honest until a real model service is integrated."""

    def dispatch(self, *, analysis_id: str, object_key: str) -> AnalysisDispatch:
        return AnalysisDispatch(provider="reserved", provider_job_id=None, accepted=False)


class HttpAnalysisProvider:
    """Transport adapter for a separately deployed model service."""

    def __init__(self):
        self.settings = get_settings()

    def dispatch(self, *, analysis_id: str, object_key: str) -> AnalysisDispatch:
        payload = json.dumps(
            {
                "contract_version": self.settings.provider_contract_version,
                "analysis_id": analysis_id,
                "input_url": "{}/internal/v1/analyses/{}/input".format(
                    self.settings.public_api_base_url.rstrip("/"), analysis_id
                ),
                "callback_url": "{}/internal/v1/analyses/{}/result".format(
                    self.settings.public_api_base_url.rstrip("/"), analysis_id
                ),
            }
        ).encode("utf-8")
        headers = {"Content-Type": "application/json", "Idempotency-Key": analysis_id}
        if self.settings.provider_api_token:
            headers["Authorization"] = "Bearer {}".format(self.settings.provider_api_token)
        outgoing = request.Request(self.settings.provider_submit_url, data=payload, headers=headers, method="POST")
        try:
            with request.urlopen(outgoing, timeout=self.settings.provider_request_timeout_seconds) as response:
                body = json.load(response)
        except HTTPError as exc:
            code = "provider_auth_failed" if exc.code in (401, 403) else "provider_unavailable"
            raise ProviderDispatchError(code, exc.code == 429 or exc.code >= 500) from exc
        except (URLError, TimeoutError) as exc:
            raise ProviderDispatchError("provider_unavailable", True) from exc
        except (ValueError, TypeError) as exc:
            raise ProviderDispatchError("provider_contract_invalid", False) from exc
        return AnalysisDispatch(
            provider=self.settings.provider_name,
            provider_job_id=body.get("provider_job_id"),
            accepted=bool(body.get("accepted")),
        )


class DemoAnalysisProvider:
    """Deterministic contract simulator. It does not inspect image content."""

    provider_name = "contract-demo"

    def result(self, scenario: str) -> Dict:
        if scenario == "unable":
            return {
                "contract_version": "provider-result-v1",
                "status": "unable",
                "quality_score": 42,
                "failure_code": "image_blurry",
                "quality_checks": {"face_present": True, "face_angle_ok": True, "blur_ok": True, "brightness_ok": True, "occlusion_ok": False, "eyes_visible": True, "ears_visible": False, "muzzle_visible": True, "in_distribution": True},
                "provider_trace_id": "demo-unable",
                "inference_ms": 12,
                "explanation": "演示结果：照片不足以进行可靠分析。",
                "model_version": "contract-demo-v1",
                "dataset_version": "synthetic-contract-v1",
            }
        variants = {
            "low": ("0.12", "low", [0, 0, 0, 0, 1]),
            "medium": ("0.48", "medium", [1, 2, 1, 0, 1]),
            "high": ("0.79", "high", [2, 2, 1, 1, 2]),
        }
        pain, risk, scores = variants.get(scenario, variants["low"])
        return {
            "contract_version": "provider-result-v1",
            "status": "succeeded",
            "quality_score": 94,
            "pain_score": pain,
            "risk_level": risk,
            "confidence": "0.91",
            "explanation": "演示结果：此数据仅用于验证软件闭环，未分析图片内容。",
            "model_version": "contract-demo-v1",
            "dataset_version": "synthetic-contract-v1",
            "quality_checks": {"face_present": True, "face_angle_ok": True, "blur_ok": True, "brightness_ok": True, "occlusion_ok": True, "eyes_visible": True, "ears_visible": True, "muzzle_visible": True, "in_distribution": True},
            "provider_trace_id": "demo-{}".format(scenario),
            "inference_ms": 12,
            "fgs": dict(zip(("ear_score", "orbital_score", "muzzle_score", "whisker_score", "head_score"), scores)),
        }


def get_analysis_provider() -> AnalysisProvider:
    settings = get_settings()
    if settings.analysis_provider == "http":
        return HttpAnalysisProvider()
    return ReservedAnalysisProvider()
