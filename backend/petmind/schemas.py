from datetime import date, datetime
from decimal import Decimal
from typing import List, Literal, Optional, Tuple
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator

from .models import AnalysisStatus, FeedbackAgreement, MediaStatus, RiskLevel, UsageScope, UserKind, VetVisit
from .observation import ObservationReport


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class SessionTokensOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    access_expires_at: datetime
    refresh_expires_at: datetime
    user_id: str
    user_kind: UserKind
    email: Optional[str] = None


class RegisterIn(BaseModel):
    email: str = Field(min_length=5, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    password: str = Field(min_length=8, max_length=128)
    invite_code: Optional[str] = Field(default=None,min_length=16,max_length=200)


class LoginIn(RegisterIn):
    pass


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=32, max_length=200)


class SessionOut(ORMModel):
    id: str
    expires_at: datetime
    refresh_expires_at: datetime
    user_agent: Optional[str]
    last_used_at: datetime
    created_at: datetime


class ConsentUpdate(BaseModel):
    training_consent: bool


class ConsentOut(ORMModel):
    training_consent: bool
    training_consent_at: Optional[datetime]


class CatCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    sex: Literal["male", "female", "unknown"]
    birth_date: date
    breed: Optional[str] = Field(default=None, max_length=100)
    coat_color: Optional[str] = Field(default=None, max_length=60)
    coat_length: Optional[Literal["short", "long", "unknown"]] = None
    neutered: Optional[bool] = None
    weight_kg: Optional[Decimal] = Field(default=None, gt=0, le=30)
    chronic_conditions: Optional[str] = Field(default=None, max_length=2000)
    recent_surgery: Optional[str] = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_birth_date(self):
        if self.birth_date > date.today():
            raise ValueError("birth_date cannot be in the future")
        return self


class CatUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    sex: Optional[Literal["male", "female", "unknown"]] = None
    birth_date: Optional[date] = None
    breed: Optional[str] = Field(default=None, max_length=100)
    coat_color: Optional[str] = Field(default=None, max_length=60)
    coat_length: Optional[Literal["short", "long", "unknown"]] = None
    neutered: Optional[bool] = None
    weight_kg: Optional[Decimal] = Field(default=None, gt=0, le=30)
    chronic_conditions: Optional[str] = Field(default=None, max_length=2000)
    recent_surgery: Optional[str] = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_birth_date(self):
        if self.birth_date and self.birth_date > date.today():
            raise ValueError("birth_date cannot be in the future")
        return self


class CatOut(CatCreate, ORMModel):
    id: str
    created_at: datetime
    updated_at: datetime


class MediaReserveIn(BaseModel):
    cat_id: str
    content_type: Literal["image/jpeg", "image/png", "image/webp"]
    byte_size: int = Field(gt=0, le=8 * 1024 * 1024)
    sha256: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    training_policy_version: Optional[Literal["pilot-training-v1"]] = None
    usage_scope: UsageScope = UsageScope.analysis_only
    consent_granted: Literal[True]
    policy_version: Literal["P0-2026-09", "vision-external-v1"]
    consent_source: Literal["web", "native", "api"]


class MediaOut(ORMModel):
    expires_at: Optional[datetime] = None
    id: str
    cat_id: str
    object_key: str
    content_type: str
    byte_size: int
    sha256: Optional[str]
    usage_scope: UsageScope
    status: MediaStatus
    upload: Optional[dict] = None
    created_at: datetime


class MediaCompleteIn(BaseModel):
    sha256: str = Field(pattern=r"^[a-fA-F0-9]{64}$")


class AnalysisCreate(BaseModel):
    cat_id: str
    media_id: str
    client_request_id: str = Field(min_length=8, max_length=100)
    force_reanalysis: bool = Field(default=False,strict=True)
    demo_scenario: Optional[Literal["low", "medium", "high", "unable"]] = None


class FGSOut(ORMModel):
    ear_score: int = Field(ge=0, le=2, strict=True)
    orbital_score: int = Field(ge=0, le=2, strict=True)
    muzzle_score: int = Field(ge=0, le=2, strict=True)
    whisker_score: int = Field(ge=0, le=2, strict=True)
    head_score: int = Field(ge=0, le=2, strict=True)


class FGSSummary(BaseModel):
    total: int
    max_score: Literal[10] = 10
    normalized_score: Decimal
    action: Literal["monitor", "contact_vet"]
    interpretation: str
    source: Literal["provider_fgs"] = "provider_fgs"
    rule_version: Literal["fgs-five-units-v1"] = "fgs-five-units-v1"


def summarize_fgs(fgs: FGSOut) -> FGSSummary:
    """Arithmetic over supplied observations, not a landmark-to-pain model.

    All five units are required. The inclusive 4/10 contact-vet threshold
    follows https://www.felinegrimacescale.com/practice-your-skills .
    """
    total = sum(fgs.model_dump().values())
    return FGSSummary(
        total=total, normalized_score=Decimal(total) / 10,
        action="contact_vet" if total >= 4 else "monitor",
        interpretation=("面部疼痛观察评分达到联系兽医的参考阈值，请咨询兽医；不是整体健康评分。"
                        if total >= 4 else
                        "面部疼痛观察评分未达到参考阈值，不能证明健康或排除疼痛；持续异常时请咨询兽医。"),
    )


class QualityChecksOut(BaseModel):
    face_present: bool
    face_angle_ok: bool
    blur_ok: bool
    brightness_ok: bool
    occlusion_ok: bool
    eyes_visible: bool
    ears_visible: bool
    muzzle_visible: bool
    in_distribution: bool


class FailureCode(str, Enum):
    face_not_present = "face_not_present"
    face_angle_invalid = "face_angle_invalid"
    image_blurry = "image_blurry"
    brightness_invalid = "brightness_invalid"
    face_occluded = "face_occluded"
    eyes_not_visible = "eyes_not_visible"
    ears_not_visible = "ears_not_visible"
    muzzle_not_visible = "muzzle_not_visible"
    landmark_confidence_low = "landmark_confidence_low"
    model_confidence_low = "model_confidence_low"
    out_of_distribution = "out_of_distribution"
    provider_timeout = "provider_timeout"
    provider_auth_failed = "provider_auth_failed"
    provider_contract_invalid = "provider_contract_invalid"
    provider_unavailable = "provider_unavailable"
    retry_exhausted = "retry_exhausted"
    storage_unavailable = "storage_unavailable"


class AnalysisOut(ORMModel):
    image_expired: bool = False
    records_expire_at: Optional[datetime] = None
    deadline_at: Optional[datetime] = None
    cache_source_id: Optional[str] = None
    source_completed_at: Optional[datetime] = None
    marker_rule_version: Optional[str] = None
    id: str
    cat_id: str
    media_id: str
    client_request_id: str
    status: AnalysisStatus
    provider: str
    provider_job_id: Optional[str]
    attempt_count: int
    simulated: bool
    quality_score: Optional[int]
    pain_score: Optional[Decimal]
    risk_level: Optional[RiskLevel]
    confidence: Optional[Decimal]
    quality_checks: Optional[dict]
    explanation: Optional[str]
    observation: Optional[ObservationReport] = None
    failure_code: Optional[str]
    model_version: Optional[str]
    dataset_version: Optional[str]
    contract_version: Optional[str]
    provider_trace_id: Optional[str]
    inference_ms: Optional[int]
    fgs: Optional[FGSOut]
    created_at: datetime
    completed_at: Optional[datetime]

    @computed_field
    @property
    def observation_summary(self) -> Optional[dict]:
        if self.simulated or self.status not in (AnalysisStatus.succeeded, AnalysisStatus.unable) or self.observation is None:
            return None
        return self.observation.reference_summary

    @computed_field
    @property
    def fgs_summary(self) -> Optional[FGSSummary]:
        if self.status != AnalysisStatus.succeeded or self.simulated or self.fgs is None:
            return None
        # Old records may predate the quality gate. Do not produce new summaries for them.
        checks = tuple(QualityChecksOut.model_fields)
        if (self.quality_score is None or self.quality_score < 60 or
                not self.quality_checks or
                not all(self.quality_checks.get(key) is True for key in checks)):
            return None
        return summarize_fgs(self.fgs)


class ProviderResultIn(BaseModel):
    contract_version: Literal["provider-result-v1"]
    status: Literal["succeeded", "unable", "failed"]
    quality_score: Optional[int] = Field(default=None, ge=0, le=100)
    pain_score: Optional[Decimal] = Field(default=None, ge=0, le=1)
    risk_level: Optional[RiskLevel] = None
    confidence: Optional[Decimal] = Field(default=None, ge=0, le=1)
    explanation: Optional[str] = Field(default=None, max_length=2000)
    failure_code: Optional[FailureCode] = None
    model_version: str = Field(min_length=1, max_length=100)
    dataset_version: str = Field(min_length=1, max_length=100)
    quality_checks: Optional[QualityChecksOut] = None
    provider_trace_id: str = Field(min_length=1, max_length=120)
    inference_ms: int = Field(ge=0, le=600000)
    fgs: Optional[FGSOut] = None

    @model_validator(mode="after")
    def enforce_result_shape(self):
        if self.status == "succeeded":
            if self.quality_score is None or self.quality_score < 60:
                raise ValueError("quality_score below 60 must produce unable, not succeeded")
            if None in (self.pain_score, self.risk_level, self.confidence, self.fgs):
                raise ValueError("succeeded result requires pain_score, risk_level, confidence and fgs")
            if self.failure_code:
                raise ValueError("succeeded result cannot include failure_code")
            if self.quality_checks is None:
                raise ValueError("succeeded result requires quality_checks")
            if not all(self.quality_checks.model_dump().values()):
                raise ValueError("failed quality checks must produce unable, not succeeded")
        else:
            if any(value is not None for value in (self.pain_score, self.risk_level, self.fgs)):
                raise ValueError("unable/failed result cannot include pain conclusion or FGS scores")
            if not self.failure_code:
                raise ValueError("unable/failed result requires failure_code")
            if self.status == "unable" and self.quality_score is None:
                raise ValueError("unable result requires quality_score")
        return self


class ProviderInputOut(BaseModel):
    contract_version: Literal["provider-input-v1"] = "provider-input-v1"
    analysis_id: str
    provider: str
    media: dict
    result_contract: str = "provider-result-v1"
    callback_url: str


class FeedbackIn(BaseModel):
    understands_result: Optional[bool] = Field(default=None, strict=True)
    agreement: FeedbackAgreement
    vet_visit: VetVisit = VetVisit.undisclosed
    note: Optional[str] = Field(default=None, max_length=1000)


class FeedbackOut(FeedbackIn, ORMModel):
    analysis_id: str
    created_at: datetime
    updated_at: datetime


class TrendPoint(BaseModel):
    analysis_id: str
    observed_at: datetime
    pain_score: Decimal
    risk_level: RiskLevel
    confidence: Decimal


class TrendOut(BaseModel):
    cat_id: str
    days: int
    points: List[TrendPoint]
    baseline: dict = Field(default_factory=lambda: {"status": "not_enabled", "reason": "P1 capability is reserved"})


class CapabilityOut(BaseModel):
    browse_only: bool = False
    api_version: str
    environment: str
    provider: str
    face_analysis: dict
    medical_boundary: str


class AnalysisPage(BaseModel):
    items: List[AnalysisOut]
    next_cursor: Optional[str]


class HomeSummaryOut(BaseModel):
    cat_id: str
    observed_today: bool
    latest_analysis: Optional[AnalysisOut]
    total_observations: int
    observed_days_last_7: int


class LandmarkPreviewIn(BaseModel):
    box: Tuple[float, float, float, float]
    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")


class LandmarkPreviewOut(BaseModel):
    status: Literal["landmarks_ready"]
    image_width: int
    image_height: int
    box: Tuple[float, float, float, float]
    points: List[Tuple[float, float]] = Field(min_length=48, max_length=48)
    coordinate_space: Literal["face_box_normalized"]
    capability_note: str
