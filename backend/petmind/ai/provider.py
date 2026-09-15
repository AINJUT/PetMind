from dataclasses import dataclass
from typing import Dict, Optional, Protocol


@dataclass(frozen=True)
class AnalysisDispatch:
    provider: str
    provider_job_id: Optional[str]
    accepted: bool


class AnalysisProvider(Protocol):
    """Boundary for a future face/quality/FGS model service."""

    def dispatch(self, *, analysis_id: str, object_key: str) -> AnalysisDispatch:
        ...


class ReservedAnalysisProvider:
    """Keeps the workflow honest until a real model service is integrated."""

    def dispatch(self, *, analysis_id: str, object_key: str) -> AnalysisDispatch:
        return AnalysisDispatch(provider="reserved", provider_job_id=None, accepted=False)


class DemoAnalysisProvider:
    """Deterministic contract simulator. It does not inspect image content."""

    provider_name = "contract-demo"

    def result(self, scenario: str) -> Dict:
        if scenario == "unable":
            return {
                "status": "unable",
                "quality_score": 42,
                "failure_code": "demo_image_quality_low",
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
            "status": "succeeded",
            "quality_score": 94,
            "pain_score": pain,
            "risk_level": risk,
            "confidence": "0.91",
            "explanation": "演示结果：此数据仅用于验证软件闭环，未分析图片内容。",
            "model_version": "contract-demo-v1",
            "dataset_version": "synthetic-contract-v1",
            "fgs": dict(zip(("ear_score", "orbital_score", "muzzle_score", "whisker_score", "head_score"), scores)),
        }
