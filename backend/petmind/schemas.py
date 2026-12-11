from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Literal, Optional, Tuple
from enum import Enum

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator

from .models import AnalysisStatus, FeedbackAgreement, MediaStatus, RiskLevel, UsageScope, UserKind, VetVisit


MEDICAL_DISCLAIMER = (
    "本产品通过人工智能分析猫咪面部特征，为健康观察提供辅助信息。分析结果不能替代专业兽医检查、诊断或治疗。"
    "如果猫咪持续出现疼痛、食欲下降、活动减少、异常排泄、呼吸异常等情况，请及时咨询兽医。"
)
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


def _blank_to_none(value):
    """Treat browser form blanks as absent optional values, not bad data."""
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


def _normalize_age_months(value):
    value = _blank_to_none(value)
    if value is None or isinstance(value, bool):
        return value
    try:
        decimal_value = Decimal(str(value))
        if decimal_value.is_finite() and decimal_value == decimal_value.to_integral_value():
            return int(decimal_value)
    except (InvalidOperation, ValueError):
        pass
    return value


_SEX_VALUES = {"男": "male", "男孩": "male", "男孩子": "male", "公": "male", "male": "male",
               "女": "female", "女孩": "female", "女孩子": "female", "母": "female", "female": "female",
               "未知": "unknown", "unknown": "unknown"}
_COAT_LENGTH_VALUES = {"短毛": "short", "short": "short", "长毛": "long", "long": "long", "未知": "unknown", "unknown": "unknown"}


def _normalize_sex(value, default=None):
    value = _blank_to_none(value)
    if value is None:
        return default
    return _SEX_VALUES.get(value.lower() if isinstance(value, str) else value, value)


def _normalize_coat_length(value):
    value = _blank_to_none(value)
    if value is None:
        return None
    return _COAT_LENGTH_VALUES.get(value.lower() if isinstance(value, str) else value, value)


def _normalize_neutered(value):
    value = _blank_to_none(value)
    if isinstance(value, str):
        normalized = value.lower()
        if normalized in {"yes", "true", "已绝育", "是"}:
            return True
        if normalized in {"no", "false", "未绝育", "否"}:
            return False
        if normalized in {"unknown", "未知"}:
            return None
    return value


def _normalize_cat_aliases(data):
    if isinstance(data, dict) and "recent_surgery" not in data and "recent_surgery_note" in data:
        data = dict(data)
        data["recent_surgery"] = data["recent_surgery_note"]
    return data


class CatCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    sex: Literal["male", "female", "unknown"] = "unknown"
    birth_date: Optional[date] = None
    age_months: Optional[int] = Field(default=None, ge=0, le=360)
    breed: Optional[str] = Field(default=None, max_length=100)
    coat_color: Optional[str] = Field(default=None, max_length=60)
    coat_length: Optional[Literal["short", "long", "unknown"]] = None
    neutered: Optional[bool] = None
    weight_kg: Optional[Decimal] = Field(default=None, gt=0, le=30)
    chronic_conditions: Optional[str] = Field(default=None, max_length=2000)
    recent_surgery: Optional[str] = Field(default=None, max_length=2000)

    @model_validator(mode="before")
    @classmethod
    def normalize_aliases(cls, data):
        return _normalize_cat_aliases(data)

    @field_validator("name", mode="before")
    @classmethod
    def normalize_name(cls, value):
        return _blank_to_none(value) or ""

    @field_validator("breed", "coat_color", "chronic_conditions", "recent_surgery", mode="before")
    @classmethod
    def normalize_optional_text(cls, value):
        return _blank_to_none(value)

    @field_validator("birth_date", "weight_kg", mode="before")
    @classmethod
    def normalize_optional_values(cls, value):
        return _blank_to_none(value)

    @field_validator("age_months", mode="before")
    @classmethod
    def normalize_age(cls, value):
        return _normalize_age_months(value)

    @field_validator("sex", mode="before")
    @classmethod
    def normalize_sex(cls, value):
        return _normalize_sex(value, default="unknown")

    @field_validator("coat_length", mode="before")
    @classmethod
    def normalize_coat_length(cls, value):
        return _normalize_coat_length(value)

    @field_validator("neutered", mode="before")
    @classmethod
    def normalize_neutered(cls, value):
        return _normalize_neutered(value)

    @field_validator("recent_surgery", mode="before")
    @classmethod
    def normalize_recent_surgery(cls, value):
        if isinstance(value, bool):
            return "有" if value else "无"
        return _blank_to_none(value)

    @model_validator(mode="after")
    def validate_birth_date(self):
        if self.birth_date is not None and self.birth_date > date.today():
            raise ValueError("birth_date cannot be in the future")
        if self.birth_date is None and self.age_months is None:
            raise ValueError("birth_date or age_months is required")
        return self


class CatUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    sex: Optional[Literal["male", "female", "unknown"]] = None
    birth_date: Optional[date] = None
    age_months: Optional[int] = Field(default=None, ge=0, le=360)
    breed: Optional[str] = Field(default=None, max_length=100)
    coat_color: Optional[str] = Field(default=None, max_length=60)
    coat_length: Optional[Literal["short", "long", "unknown"]] = None
    neutered: Optional[bool] = None
    weight_kg: Optional[Decimal] = Field(default=None, gt=0, le=30)
    chronic_conditions: Optional[str] = Field(default=None, max_length=2000)
    recent_surgery: Optional[str] = Field(default=None, max_length=2000)

    @model_validator(mode="before")
    @classmethod
    def normalize_aliases(cls, data):
        return _normalize_cat_aliases(data)

    @field_validator("name", mode="before")
    @classmethod
    def normalize_name(cls, value):
        return _blank_to_none(value) or ""

    @field_validator("breed", "coat_color", "chronic_conditions", "recent_surgery", mode="before")
    @classmethod
    def normalize_optional_text(cls, value):
        return _blank_to_none(value)

    @field_validator("birth_date", "weight_kg", mode="before")
    @classmethod
    def normalize_optional_values(cls, value):
        return _blank_to_none(value)

    @field_validator("age_months", mode="before")
    @classmethod
    def normalize_age(cls, value):
        return _normalize_age_months(value)

    @field_validator("sex", mode="before")
    @classmethod
    def normalize_sex(cls, value):
        return _normalize_sex(value)

    @field_validator("coat_length", mode="before")
    @classmethod
    def normalize_coat_length(cls, value):
        return _normalize_coat_length(value)

    @field_validator("neutered", mode="before")
    @classmethod
    def normalize_neutered(cls, value):
        return _normalize_neutered(value)

    @field_validator("recent_surgery", mode="before")
    @classmethod
    def normalize_recent_surgery(cls, value):
        if isinstance(value, bool):
            return "有" if value else "无"
        return _blank_to_none(value)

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

    @staticmethod
    def _unit(score: int, label: str) -> "FGSUnitOut":
        statuses = {
            0: ("未发现明显异常", "该区域未发现明显异常的面部观察特征。"),
            1: ("轻度异常", "该区域观察到轻度变化，建议结合连续记录留意。"),
            2: ("明显异常", "该区域观察到较明显变化，建议结合猫咪整体状态持续观察。"),
        }
        status, evidence = statuses[score]
        return FGSUnitOut(score=score, label=label, status=status, evidence=evidence)

    @computed_field
    @property
    def ear(self) -> "FGSUnitOut":
        return self._unit(self.ear_score, "耳朵姿态")

    @computed_field
    @property
    def orbital(self) -> "FGSUnitOut":
        return self._unit(self.orbital_score, "眼眶收紧")

    @computed_field
    @property
    def muzzle(self) -> "FGSUnitOut":
        return self._unit(self.muzzle_score, "口鼻紧张")

    @computed_field
    @property
    def whisker(self) -> "FGSUnitOut":
        return self._unit(self.whisker_score, "胡须变化")

    @computed_field
    @property
    def head(self) -> "FGSUnitOut":
        return self._unit(self.head_score, "头部姿态")

    @computed_field
    @property
    def units(self) -> Dict[str, "FGSUnitOut"]:
        return {"ear": self.ear, "orbital": self.orbital, "muzzle": self.muzzle, "whisker": self.whisker, "head": self.head}


class FGSUnitOut(BaseModel):
    score: Optional[Literal[0, 1, 2]]
    label: str
    status: Literal["未发现明显异常", "轻度异常", "明显异常", "无法判断"]
    evidence: Optional[str] = None
    missing_reason: Optional[str] = None


FGSOut.model_rebuild()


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
    total = sum((fgs.ear_score, fgs.orbital_score, fgs.muzzle_score, fgs.whisker_score, fgs.head_score))
    return FGSSummary(
        total=total, normalized_score=Decimal(total) / 10,
        action="contact_vet" if total >= 4 else "monitor",
        interpretation=("面部疼痛观察评分达到联系兽医的参考阈值，请咨询兽医；不是整体健康评分。"
                        if total >= 4 else
                        "面部疼痛观察评分未达到参考阈值，不能证明健康或排除疼痛；持续异常时请咨询兽医。"),
    )


class QualityChecksOut(BaseModel):
    face_present: bool
    face_angle: bool = Field(validation_alias=AliasChoices("face_angle", "face_angle_ok"))
    blur: bool = Field(validation_alias=AliasChoices("blur", "blur_ok"))
    brightness: bool = Field(validation_alias=AliasChoices("brightness", "brightness_ok"))
    occlusion: bool = Field(validation_alias=AliasChoices("occlusion", "occlusion_ok"))
    eyes_visible: bool
    ears_visible: bool
    muzzle_visible: bool
    # Accepted for backward-compatible provider contracts; it is not one of
    # the eight PRD V1 quality dimensions.
    in_distribution: Optional[bool] = None

    def all_passed(self) -> bool:
        return all(value is True for key, value in self.model_dump().items() if key != "in_distribution") and self.in_distribution is not False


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
    feedback: Optional["FeedbackOut"] = None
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
        checks = ("face_present", "face_angle", "blur", "brightness", "occlusion", "eyes_visible", "ears_visible", "muzzle_visible")
        if (self.quality_score is None or self.quality_score < 60 or
                not self.quality_checks or
                not all(self.quality_checks.get(key, self.quality_checks.get(key + "_ok")) is True for key in checks)):
            return None
        return summarize_fgs(self.fgs)

    @computed_field
    @property
    def automatic_localization(self) -> Optional[dict]:
        if self.observation is None or self.observation.localization is None:
            return None
        loc = self.observation.localization
        bbox = list(loc.box) if loc.box is not None else None
        landmarks_px: List[List[float]] = []
        if bbox is not None and loc.points:
            x1, y1, x2, y2 = bbox
            bw, bh = (x2 - x1), (y2 - y1)
            landmarks_px = [[round(x1 + px * bw, 2), round(y1 + py * bh, 2)] for px, py in loc.points]
        return {
            "status": loc.status,
            "bbox": bbox,
            "box": bbox,
            "boxes": [list(b) for b in loc.boxes],
            "image_width": loc.image_width,
            "image_height": loc.image_height,
            "landmarks": landmarks_px,
            "points": [list(pt) for pt in loc.points],
            "coordinate_space": loc.coordinate_space,
            "detection_source": loc.detection_source,
            "landmark_source": loc.landmark_source,
            "detector_score": loc.detector_score,
            "verifier_score": loc.verifier_score,
            "note": loc.note,
        }

    @computed_field
    @property
    def visual_cues(self) -> Optional[Dict[str, dict]]:
        if self.simulated or self.status != AnalysisStatus.succeeded:
            return None
        if self.observation is not None and self.observation.units is not None:
            mapping = (
                ("ear", "ears", "耳朵姿态"),
                ("orbital", "eyes", "眼眶收紧"),
                ("muzzle", "muzzle", "口鼻紧张"),
                ("whisker", "whiskers", "胡须变化"),
                ("head", "head", "头部姿态"),
            )
            cues: Dict[str, dict] = {}
            for out_key, obs_key, label in mapping:
                unit = getattr(self.observation.units, obs_key)
                cues[out_key] = {
                    "score": unit.score,
                    "label": label,
                    "evidence": unit.evidence,
                    "unscorable_reason": unit.unscorable_reason,
                }
            return cues
        if self.fgs is not None:
            return {k: v.model_dump() for k, v in self.fgs.units.items()}
        return None

    @computed_field
    @property
    def medical_disclaimer(self) -> str:
        return MEDICAL_DISCLAIMER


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
            if self.risk_level == RiskLevel.unable:
                raise ValueError("succeeded result cannot have unable risk_level")
            if not self.quality_checks.all_passed():
                raise ValueError("failed quality checks must produce unable, not succeeded")
        else:
            if any(value is not None for value in (self.pain_score, self.fgs)):
                raise ValueError("unable/failed result cannot include pain conclusion or FGS scores")
            if self.risk_level not in (None, RiskLevel.unable):
                raise ValueError("unable/failed result cannot include a pain risk conclusion")
            if self.confidence is not None:
                raise ValueError("unable/failed result cannot include confidence")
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

    @field_validator("agreement", mode="before")
    @classmethod
    def normalize_legacy_agreement(cls, value):
        return "unsure" if value == "uncertain" else value

    @field_validator("vet_visit", mode="before")
    @classmethod
    def normalize_legacy_vet_visit(cls, value):
        return "skip" if value == "undisclosed" else value


class FeedbackOut(FeedbackIn, ORMModel):
    analysis_id: str
    created_at: datetime
    updated_at: datetime


AnalysisOut.model_rebuild()


class TrendPoint(BaseModel):
    analysis_id: str
    observed_at: datetime
    pain_score: Decimal
    risk_level: RiskLevel
    confidence: Decimal


class BaselineOut(BaseModel):
    ready: bool
    required_count: Literal[10] = 10
    valid_low_risk_count: int
    mean_pain_score: Optional[Decimal]
    latest_pain_score: Optional[Decimal] = None
    deviation_delta: Optional[Decimal] = None
    status: Literal["collecting", "normal", "elevated"]
    message: str


class TrendOut(BaseModel):
    cat_id: str
    days: int
    points: List[TrendPoint]
    baseline: BaselineOut


class QualityGateOut(BaseModel):
    quality_score: int = Field(ge=0, le=100)
    tier: Literal["pass", "caution", "reject"]
    quality_checks: Dict[str, bool]
    guidance: List[str]
    diagnostics: Dict[str, float | int] = Field(default_factory=dict)
    cat_present: Optional[bool] = None


TELEMETRY_EVENT_NAMES = (
    "app_open", "create_cat", "start_scan", "take_photo", "quality_fail", "quality_pass",
    "analysis_start", "analysis_success", "analysis_uncertain", "risk_low", "risk_medium",
    "risk_high", "result_feedback_agree", "result_feedback_disagree", "open_history", "open_trend",
)


class TelemetryEventIn(BaseModel):
    event_name: Literal[
        "app_open", "create_cat", "start_scan", "take_photo", "quality_fail", "quality_pass",
        "analysis_start", "analysis_success", "analysis_uncertain", "risk_low", "risk_medium",
        "risk_high", "result_feedback_agree", "result_feedback_disagree", "open_history", "open_trend",
    ]
    cat_id: Optional[str] = None
    analysis_id: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = Field(default=None, max_length=32)


class TelemetryEventOut(ORMModel):
    id: str
    event_name: str
    cat_id: Optional[str]
    analysis_id: Optional[str]
    metadata: Optional[Dict[str, Any]] = Field(default=None, validation_alias="event_metadata")
    created_at: datetime


class TelemetrySummaryOut(BaseModel):
    counts: Dict[str, int]
    weekly_valid_health_observations: int


class CapabilityOut(BaseModel):
    browse_only: bool = False
    api_version: str
    environment: str
    provider: str
    simulated: bool = False
    model_version: Optional[str] = None
    dataset_version: Optional[str] = None
    device: Optional[str] = None
    detector_loaded: bool = False
    landmark_loaded: bool = False
    pain_model_loaded: bool = False
    pain_model_tier: Literal["v3", "v1-ensemble", "multimodal", "demo", "reserved"] = "reserved"
    summary: Optional[str] = None
    face_analysis: dict
    medical_boundary: str


class AnalysisPage(BaseModel):
    items: List[AnalysisOut]
    next_cursor: Optional[str]


class HomeSummaryOut(BaseModel):
    cat_id: str
    cat: Optional[CatOut] = None
    observed_today: bool
    today_risk_level: Optional[RiskLevel] = None
    latest_observation_at: Optional[datetime] = None
    recent_7d_points: List[TrendPoint] = Field(default_factory=list)
    latest_analysis: Optional[AnalysisOut]
    total_observations: int
    observed_days_last_7: int


class HomeSummaryListOut(BaseModel):
    cats: List[HomeSummaryOut]


class LandmarkPreviewIn(BaseModel):
    box: Tuple[float, float, float, float]
    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")


class LandmarkPreviewByMediaIn(BaseModel):
    media_id: str = Field(min_length=1, max_length=64)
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
