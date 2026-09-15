from dataclasses import dataclass
from typing import Optional, Protocol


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

