"""Uncalibrated owner-facing observations, separate from the legacy pain contract."""
from typing import Annotated, List, Literal, Optional, Tuple
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .fgs_rubric import MARKER_VERSION, compute_facial_marker


class StrictObservationModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ObservationUnit(StrictObservationModel):
    score: Optional[int] = Field(ge=0, le=2, strict=True)
    evidence: str = Field(min_length=1, max_length=500)
    unscorable_reason: Optional[str] = Field(min_length=1, max_length=300)

    @model_validator(mode="after")
    def require_unknown_reason(self):
        if not self.evidence.strip() or (self.unscorable_reason is not None and not self.unscorable_reason.strip()):
            raise ValueError("evidence and missing reasons cannot be blank")
        if (self.score is None) != (self.unscorable_reason is not None):
            raise ValueError("unknown scores require a reason; scored units cannot have one")
        return self


class ObservationUnits(StrictObservationModel):
    ears: ObservationUnit
    eyes: ObservationUnit
    muzzle: ObservationUnit
    whiskers: ObservationUnit
    head: ObservationUnit


Coordinate = Annotated[float, Field(ge=0, le=1000, allow_inf_nan=False)]
FaceBox = Annotated[List[Coordinate], Field(min_length=4, max_length=4)]


class FaceDetection(StrictObservationModel):
    boxes: List[FaceBox] = Field(max_length=5)

    @model_validator(mode="after")
    def valid_boxes(self):
        for x1, y1, x2, y2 in self.boxes:
            if x1 >= x2 or y1 >= y2:
                raise ValueError("face boxes must have positive area")
        return self


class AutomaticLocalization(StrictObservationModel):
    status: Literal["landmarks_ready", "face_located", "no_face", "multiple_faces", "unusable_image", "detection_unavailable"]
    image_width: int
    image_height: int
    boxes: List[Tuple[float, float, float, float]] = Field(default_factory=list)
    box: Optional[Tuple[float, float, float, float]] = None
    points: List[Tuple[float, float]] = Field(default_factory=list, max_length=48)
    coordinate_space: Literal["face_box_normalized"] = "face_box_normalized"
    detection_source: Literal["multimodal_model", "local_ssd"] = "multimodal_model"
    landmark_source: Optional[Literal["local_catflw_48"]] = None
    note: str


class ObservationContent(StrictObservationModel):
    face_detection: Optional[FaceDetection] = None
    awake_state: Optional[Literal["awake", "asleep", "uncertain"]] = None
    head_context_visible: Optional[bool] = Field(default=None, strict=True)
    image_usable: bool = Field(strict=True)
    summary: str = Field(min_length=1, max_length=1000)
    units: ObservationUnits
    next_steps: List[str] = Field(min_length=1, max_length=5)
    limitations: List[str] = Field(min_length=1, max_length=5)

    @model_validator(mode="after")
    def check_consistency(self):
        if self.awake_state in ("asleep", "uncertain") and (self.image_usable or any(unit.score is not None for unit in self.unit_values)):
            raise ValueError("non-awake observations must be unusable and unscored")
        if self.head_context_visible is False and self.units.head.score is not None:
            raise ValueError("head scoring requires visible head/neck/shoulder context")
        if self.face_detection is not None and len(self.face_detection.boxes) != 1 and self.image_usable:
            raise ValueError("a usable observation requires exactly one detected cat face")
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
        scores = [unit.score for unit in self.unit_values if unit.score is not None]
        return sum(scores) if self.image_usable and len(scores) >= 4 else None

    @property
    def reference_summary(self):
        total = self.reference_total
        count = sum(unit.score is not None for unit in self.unit_values)
        maximum = 2 * count if total is not None else None
        ratio = total / maximum if maximum else None
        scores = [unit.score for unit in self.unit_values if unit.score is not None]
        code, text = compute_facial_marker(scores, usable=self.image_usable)
        return {"marker_code": code, "marker_text": text, "marker_version": MARKER_VERSION, "total": total, "max_score": maximum, "ratio": ratio,
                "status": "estimated" if total is not None else "unable", "scorable_count": count,
                "action": "contact_vet" if ratio is not None and ratio >= 0.4 else "observe",
                "source": "multimodal_reference", "clinically_validated": False}


class VisionObservationResponse(ObservationContent):
    """Remote model response; it cannot supply local landmark coordinates."""
    face_detection: FaceDetection
    awake_state: Literal["awake", "asleep", "uncertain"]
    head_context_visible: bool = Field(strict=True)


class LocalPrediction(StrictObservationModel):
    label: Literal["pain", "no_pain"]
    score: float = Field(ge=0, le=1)
    threshold: float = Field(ge=0, le=1)


class ObservationReport(ObservationContent):
    """Persisted report, including optional server-generated localization."""
    local_prediction: Optional[LocalPrediction] = None
    localization: Optional[AutomaticLocalization] = None
