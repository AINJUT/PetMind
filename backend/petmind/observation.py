"""Uncalibrated owner-facing observations, separate from the legacy pain contract."""
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictObservationModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ObservationUnit(StrictObservationModel):
    score: Optional[int] = Field(ge=0, le=2, strict=True)
    evidence: str = Field(min_length=1, max_length=500)
    unscorable_reason: Optional[str] = Field(min_length=1, max_length=300)

    @model_validator(mode="after")
    def require_unknown_reason(self):
        if (self.score is None) != (self.unscorable_reason is not None):
            raise ValueError("unknown scores require a reason; scored units cannot have one")
        return self


class ObservationUnits(StrictObservationModel):
    ears: ObservationUnit
    eyes: ObservationUnit
    muzzle: ObservationUnit
    whiskers: ObservationUnit
    head: ObservationUnit


class ObservationReport(StrictObservationModel):
    image_usable: bool = Field(strict=True)
    summary: str = Field(min_length=1, max_length=1000)
    units: ObservationUnits
    next_steps: List[str] = Field(min_length=1, max_length=5)
    limitations: List[str] = Field(min_length=1, max_length=5)

    @model_validator(mode="after")
    def check_consistency(self):
        if not self.image_usable and any(unit.score is not None for unit in self.unit_values):
            raise ValueError("unusable images cannot have scores")
        if any(not item.strip() or len(item) > 500 for item in self.next_steps + self.limitations):
            raise ValueError("observation text must contain 1 to 500 characters")
        return self

    @property
    def unit_values(self):
        return [getattr(self.units, name) for name in ObservationUnits.model_fields]

    @property
    def reference_total(self):
        scores = [unit.score for unit in self.unit_values]
        return sum(scores) if self.image_usable and all(score is not None for score in scores) else None

    @property
    def reference_summary(self):
        total = self.reference_total
        return {"total": total, "max_score": 10,
                "scorable_count": sum(unit.score is not None for unit in self.unit_values),
                "action": "contact_vet" if total is not None and total >= 4 else "observe",
                "source": "multimodal_reference", "clinically_validated": False}
