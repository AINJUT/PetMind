from datetime import date, datetime
from decimal import Decimal
from typing import List, Literal, Optional, Tuple
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .models import AnalysisStatus, FeedbackAgreement, MediaStatus, RiskLevel, UsageScope, UserKind, VetVisit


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
    usage_scope: UsageScope = UsageScope.analysis_only
    consent_granted: Literal[True]
    policy_version: Literal["P0-2026-09"]
    consent_source: Literal["web", "native", "api"]


class MediaOut(ORMModel):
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
    demo_scenario: Optional[Literal["low", "medium", "high", "unable"]] = None


class FGSOut(ORMModel):
    ear_score: int = Field(ge=0, le=2)
    orbital_score: int = Field(ge=0, le=2)
    muzzle_score: int = Field(ge=0, le=2)
    whisker_score: int = Field(ge=0, le=2)
    head_score: int = Field(ge=0, le=2)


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
    failure_code: Optional[str]
    model_version: Optional[str]
    dataset_version: Optional[str]
    contract_version: Optional[str]
    provider_trace_id: Optional[str]
    inference_ms: Optional[int]
    fgs: Optional[FGSOut]
    created_at: datetime
    completed_at: Optional[datetime]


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
