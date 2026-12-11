import secrets
from datetime import timedelta
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from .ai import AnalysisProvider
from .config import get_settings, resolve_analysis_provider
from .fgs_rubric import MARKER_VERSION
from .models import Analysis, AnalysisConsent, AnalysisStatus, Cat, Feedback, FGSResult, MediaAsset, MediaStatus, RiskLevel, User, new_id, utcnow
from .quality_gate import QUALITY_DIMENSIONS, inspect_image
from .security import hash_token
from .schemas import AnalysisCreate, FeedbackIn, MediaReserveIn, ProviderResultIn
from .storage import get_storage


def owned_cat(db: Session, user: User, cat_id: str) -> Cat:
    cat = db.scalar(select(Cat).where(Cat.id == cat_id, Cat.user_id == user.id))
    if not cat:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="cat not found")
    return cat


def owned_media(db: Session, user: User, media_id: str) -> MediaAsset:
    media = db.scalar(select(MediaAsset).where(MediaAsset.id == media_id, MediaAsset.user_id == user.id))
    if not media:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="media not found")
    return media


def owned_analysis(db: Session, user: User, analysis_id: str) -> Analysis:
    analysis = db.scalar(
        select(Analysis)
        .options(selectinload(Analysis.fgs), selectinload(Analysis.feedback))
        .where(Analysis.id == analysis_id, Analysis.user_id == user.id)
    )
    if not analysis:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="analysis not found")
    return analysis


def reserve_media(db: Session, user: User, body: MediaReserveIn):
    owned_cat(db, user, body.cat_id)
    if get_settings().pilot_enabled:
        from .pilot_access import assert_pilot_access
        assert_pilot_access(db,user,utcnow())
        if body.usage_scope.value=='training_opt_in' and body.training_policy_version!='pilot-training-v1':raise HTTPException(409,'training_notice_required')
    if body.usage_scope.value == "training_opt_in" and not user.training_consent:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="training usage requires active user consent",
        )
    extension = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}[body.content_type]
    media_id = new_id()
    raw_upload_token = secrets.token_urlsafe(32)
    media = MediaAsset(
        id=media_id,
        user_id=user.id,
        cat_id=body.cat_id,
        object_key="users/{}/cats/{}/media/{}.{}".format(user.id, body.cat_id, media_id, extension),
        content_type=body.content_type,
        byte_size=body.byte_size,
        sha256=body.sha256.lower(),
        upload_token_hash=hash_token(raw_upload_token),
        usage_scope=body.usage_scope,
        training_policy_version=body.training_policy_version,
    )
    if get_settings().pilot_enabled:media.expires_at=utcnow()+timedelta(days=30)
    db.add(media)
    db.flush()
    db.add(AnalysisConsent(
        user_id=user.id,
        cat_id=body.cat_id,
        media_id=media.id,
        policy_version=body.policy_version,
        source=body.consent_source,
    ))
    db.commit()
    db.refresh(media)
    return media, raw_upload_token


def create_analysis(
    db: Session,
    user: User,
    body: AnalysisCreate,
    provider: AnalysisProvider,
) -> Analysis:
    # Serialize submissions per account before reading idempotency and consent.
    db.execute(update(User).where(User.id==user.id).values(id=User.id))
    existing = db.scalar(
        select(Analysis)
        .options(selectinload(Analysis.fgs))
        .where(Analysis.user_id == user.id, Analysis.client_request_id == body.client_request_id)
    )
    if existing:
        if existing.cat_id != body.cat_id or existing.media_id != body.media_id or existing.force_reanalysis != body.force_reanalysis:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="client_request_id reused with different input")
        return existing
    if get_settings().local_browse_only:raise HTTPException(503,'local_browse_only')
    owned_cat(db, user, body.cat_id)
    media = owned_media(db, user, body.media_id)
    if media.cat_id != body.cat_id:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="media belongs to another cat")
    from .security import as_aware
    if media.expires_at and as_aware(media.expires_at)<=utcnow():raise HTTPException(410,'image_expired')
    if media.status != MediaStatus.uploaded:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="media upload is not complete")
    consent = db.scalar(select(AnalysisConsent).where(
        AnalysisConsent.media_id == media.id,
        AnalysisConsent.user_id == user.id,
        AnalysisConsent.cat_id == body.cat_id,
        AnalysisConsent.consumed_at.is_(None),
        AnalysisConsent.revoked_at.is_(None),
    ))
    if not consent:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="active analysis consent is required")
    settings = get_settings()
    effective_provider = resolve_analysis_provider(settings)
    if effective_provider == "multimodal":
        if not settings.multimodal_ready:
            raise HTTPException(status_code=503, detail="multimodal service is not configured")
        if consent.policy_version != "vision-external-v1":
            raise HTTPException(status_code=409, detail="external image processing consent is required")
    if settings.pilot_enabled:
        from .pilot_access import assert_pilot_access
        assert_pilot_access(db,user,utcnow())
    if effective_provider=='multimodal' and not body.force_reanalysis:
        from .pilot_jobs import ACTIVE
        pending=db.scalar(select(Analysis.id).join(MediaAsset,Analysis.media_id==MediaAsset.id).where(Analysis.user_id==user.id,Analysis.cat_id==body.cat_id,MediaAsset.sha256==media.sha256,Analysis.status.in_(ACTIVE),Analysis.request_model==settings.multimodal_model).limit(1))
        if pending:raise HTTPException(409,'same_photo_analysis_pending')
    reusable=None
    if effective_provider=='multimodal' and not body.force_reanalysis:
        from .pilot_jobs import find_reusable_result
        reusable=find_reusable_result(db,user,body.cat_id,media.sha256,settings.multimodal_model,MARKER_VERSION,utcnow())
    analysis = Analysis(
        user_id=user.id,
        cat_id=body.cat_id,
        media_id=body.media_id,
        client_request_id=body.client_request_id,
        force_reanalysis=body.force_reanalysis,
        deadline_at=utcnow()+timedelta(seconds=120) if effective_provider=='multimodal' and reusable is None else None,
        request_model=settings.multimodal_model if effective_provider=='multimodal' else None,
        marker_rule_version=MARKER_VERSION if effective_provider=='multimodal' else None,
    )
    if settings.pilot_enabled:
        from .pilot_access import campaign
        analysis.records_expire_at=as_aware(campaign(db).ends_at)+timedelta(days=90)
    db.add(analysis)
    db.flush()
    consent.analysis_id = analysis.id
    consent.consumed_at = utcnow()
    # Quality assessment is deliberately local and happens before any external
    # analysis dispatch or pilot quota/budget reservation.  A rejected photo is
    # terminal: no FGS, pain score, or confidence is manufactured for it.
    try:
        gate = inspect_image(get_storage().read_bytes(media))
    except Exception:
        gate = None
    if gate is None or not gate.accepted:
        checks = gate.quality_checks if gate else {name: False for name in QUALITY_DIMENSIONS}
        failed = next((name for name in QUALITY_DIMENSIONS if not checks[name]), "face_present")
        failure_codes = {
            "face_present": "face_not_present", "face_angle": "face_angle_invalid", "blur": "image_blurry",
            "brightness": "brightness_invalid", "occlusion": "face_occluded", "eyes_visible": "eyes_not_visible",
            "ears_visible": "ears_not_visible", "muzzle_visible": "muzzle_not_visible",
        }
        analysis.status = AnalysisStatus.unable
        analysis.provider = "local-quality-gate"
        analysis.deadline_at = None
        analysis.quality_score = gate.quality_score if gate else 0
        analysis.quality_checks = checks
        analysis.pain_score = None
        analysis.risk_level = RiskLevel.unable
        analysis.confidence = None
        analysis.failure_code = "storage_unavailable" if gate is None else failure_codes[failed]
        guidance = gate.guidance if gate else ["图片暂时无法读取，请重新上传清晰、正面的猫脸照片。"]
        analysis.explanation = "当前照片不足以进行可靠的健康观察。" + "".join(guidance)
        analysis.model_version = "local-quality-gate-v1"
        analysis.dataset_version = "local-heuristics-v1"
        analysis.contract_version = "quality-gate-v1"
        analysis.inference_ms = 0
        analysis.completed_at = utcnow()
        db.commit()
        return owned_analysis(db, user, analysis.id)

    # Persist a pre-analysis audit trail even when a provider later supplies a
    # more detailed quality score.  It is real local image analysis, never a
    # clinical claim and never a simulated score.
    analysis.quality_score = gate.quality_score
    analysis.quality_checks = gate.quality_checks
    settings = get_settings()
    effective_provider = resolve_analysis_provider(settings)
    if body.demo_scenario:
        if effective_provider != "demo" or settings.environment not in ("development", "test"):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="demo scenario is disabled")
        analysis.provider = "contract-demo"
        analysis.provider_job_id = "demo:{}".format(body.demo_scenario)
        analysis.status = AnalysisStatus.queued
    else:
        analysis.provider = (
            "multimodal"
            if effective_provider == "multimodal"
            else "local-vision"
            if effective_provider == "local"
            else settings.provider_name
        )
        analysis.provider_job_id = None
        analysis.status = AnalysisStatus.queued
    if reusable is not None:
        import copy
        for key in ('observation','explanation','provider_trace_id','provider_job_id','model_version','contract_version','status','failure_code'):
            setattr(analysis,key,copy.deepcopy(getattr(reusable,key)))
        analysis.cache_source_id=reusable.id;analysis.source_completed_at=reusable.completed_at;analysis.completed_at=utcnow()
    elif settings.pilot_enabled:
        from .pilot_quota import reserve_quota
        from .pilot_budget import reserve_budget
        if not settings.pilot_pricing_valid_until or as_aware(settings.pilot_pricing_valid_until)<=utcnow():
            raise HTTPException(503,'pilot_pricing_not_verified')
        reserve_quota(db,user,analysis.id,utcnow())
        reserve_budget(db,analysis.id,settings.pilot_request_ceiling_cny,settings.pilot_pricing_version)
    db.commit()
    return owned_analysis(db, user, analysis.id)


def apply_provider_result(db: Session, analysis: Analysis, body: ProviderResultIn) -> Analysis:
    if analysis.status in (AnalysisStatus.succeeded, AnalysisStatus.unable, AnalysisStatus.failed):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="analysis is already terminal")
    analysis.status = AnalysisStatus(body.status)
    analysis.quality_score = body.quality_score
    analysis.pain_score = body.pain_score
    analysis.risk_level = body.risk_level if body.status == "succeeded" else RiskLevel.unable
    analysis.confidence = body.confidence
    analysis.quality_checks = body.quality_checks.model_dump(exclude_none=True) if body.quality_checks else None
    analysis.explanation = _safe_explanation(body)
    analysis.failure_code = body.failure_code
    analysis.model_version = body.model_version
    analysis.dataset_version = body.dataset_version
    analysis.contract_version = body.contract_version
    analysis.provider_trace_id = body.provider_trace_id
    analysis.inference_ms = body.inference_ms
    analysis.completed_at = utcnow()
    if body.fgs:
        analysis.fgs = FGSResult(
            analysis_id=analysis.id,
            **body.fgs.model_dump(include={"ear_score", "orbital_score", "muzzle_score", "whisker_score", "head_score"}),
        )
    db.commit()
    return analysis


def _safe_explanation(body: ProviderResultIn) -> str:
    """Build a bounded observation explanation rather than echoing diagnosis text."""
    if body.status != "succeeded" or body.fgs is None:
        return "当前照片不足以进行可靠的健康观察，请根据提示重新拍摄清晰、正面的猫脸照片。"
    labels = (
        ("耳朵姿态", body.fgs.ear_score), ("眼眶收紧", body.fgs.orbital_score),
        ("口鼻紧张", body.fgs.muzzle_score), ("胡须变化", body.fgs.whisker_score),
        ("头部姿态", body.fgs.head_score),
    )
    notable = [label for label, score in labels if score > 0]
    if not notable:
        return "本次图像中五项面部观察未发现明显异常特征；这仅是一次健康观察辅助信息，建议结合连续记录留意变化。"
    return "本次图像中{}观察到变化，建议结合猫咪整体状态和连续记录继续观察；该结果不构成诊断。".format("、".join(notable))


def save_feedback(db: Session, analysis: Analysis, body: FeedbackIn) -> Feedback:
    if analysis.status not in (AnalysisStatus.succeeded, AnalysisStatus.unable):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="feedback requires a completed observation")
    if body.understands_result is not None:
        from .models import PilotInvite
        invite=db.scalar(select(PilotInvite).where(PilotInvite.user_id==analysis.user_id))
        if invite:invite.understands_result=body.understands_result
    if analysis.feedback:
        for key, value in body.model_dump().items():
            setattr(analysis.feedback, key, value)
        analysis.feedback.updated_at = utcnow()
        feedback = analysis.feedback
    else:
        feedback = Feedback(analysis_id=analysis.id, **body.model_dump())
        db.add(feedback)
    db.commit()
    db.refresh(feedback)
    return feedback


def list_analyses_query(user: User, cat_id: Optional[str] = None, status_value: Optional[AnalysisStatus] = None):
    query = (
        select(Analysis)
        .options(selectinload(Analysis.fgs), selectinload(Analysis.feedback))
        .where(Analysis.user_id == user.id)
        .order_by(Analysis.created_at.desc(), Analysis.id.desc())
    )
    if cat_id:
        query = query.where(Analysis.cat_id == cat_id)
    if status_value:
        query = query.where(Analysis.status == status_value)
    return query


def trend_query(user: User, cat_id: str, days: int):
    filters = (
        Analysis.user_id == user.id,
        Analysis.cat_id == cat_id,
        Analysis.status == AnalysisStatus.succeeded,
        Analysis.simulated.is_(False),
        Analysis.pain_score.is_not(None),
        Analysis.risk_level.is_not(None),
        Analysis.confidence.is_not(None),
    )
    # `0` is the explicit all-history range.  It must not be converted to a
    # zero-day cutoff: the UI's "全部" control is a true trend range, not just
    # an unfiltered history list below a 90-day chart.
    if days > 0:
        filters += (Analysis.created_at >= utcnow() - timedelta(days=days),)
    return select(Analysis).where(*filters).order_by(Analysis.created_at.asc())
