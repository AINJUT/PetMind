import secrets
from datetime import timedelta
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .ai import AnalysisProvider
from .config import get_settings
from .models import Analysis, AnalysisConsent, AnalysisStatus, Cat, Feedback, FGSResult, MediaAsset, MediaStatus, User, new_id, utcnow
from .security import hash_token
from .schemas import AnalysisCreate, FeedbackIn, MediaReserveIn, ProviderResultIn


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
    )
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
    existing = db.scalar(
        select(Analysis)
        .options(selectinload(Analysis.fgs))
        .where(Analysis.user_id == user.id, Analysis.client_request_id == body.client_request_id)
    )
    if existing:
        if existing.cat_id != body.cat_id or existing.media_id != body.media_id:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="client_request_id reused with different input")
        return existing
    owned_cat(db, user, body.cat_id)
    media = owned_media(db, user, body.media_id)
    if media.cat_id != body.cat_id:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="media belongs to another cat")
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
    if settings.analysis_provider == "multimodal":
        if not settings.multimodal_ready:
            raise HTTPException(status_code=503, detail="multimodal service is not configured")
        if consent.policy_version != "vision-external-v1":
            raise HTTPException(status_code=409, detail="external image processing consent is required")
    analysis = Analysis(
        user_id=user.id,
        cat_id=body.cat_id,
        media_id=body.media_id,
        client_request_id=body.client_request_id,
    )
    db.add(analysis)
    db.flush()
    consent.analysis_id = analysis.id
    consent.consumed_at = utcnow()
    settings = get_settings()
    if body.demo_scenario:
        if settings.analysis_provider != "demo" or settings.environment not in ("development", "test"):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="demo scenario is disabled")
        analysis.provider = "contract-demo"
        analysis.provider_job_id = "demo:{}".format(body.demo_scenario)
        analysis.status = AnalysisStatus.queued
    else:
        analysis.provider = "multimodal" if settings.analysis_provider == "multimodal" else settings.provider_name
        analysis.provider_job_id = None
        analysis.status = AnalysisStatus.queued
    db.commit()
    return owned_analysis(db, user, analysis.id)


def apply_provider_result(db: Session, analysis: Analysis, body: ProviderResultIn) -> Analysis:
    if analysis.status in (AnalysisStatus.succeeded, AnalysisStatus.unable, AnalysisStatus.failed):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="analysis is already terminal")
    analysis.status = AnalysisStatus(body.status)
    analysis.quality_score = body.quality_score
    analysis.pain_score = body.pain_score
    analysis.risk_level = body.risk_level
    analysis.confidence = body.confidence
    analysis.quality_checks = body.quality_checks.model_dump() if body.quality_checks else None
    analysis.explanation = body.explanation
    analysis.failure_code = body.failure_code
    analysis.model_version = body.model_version
    analysis.dataset_version = body.dataset_version
    analysis.contract_version = body.contract_version
    analysis.provider_trace_id = body.provider_trace_id
    analysis.inference_ms = body.inference_ms
    analysis.completed_at = utcnow()
    if body.fgs:
        analysis.fgs = FGSResult(analysis_id=analysis.id, **body.fgs.model_dump())
    db.commit()
    return analysis


def save_feedback(db: Session, analysis: Analysis, body: FeedbackIn) -> Feedback:
    if analysis.status not in (AnalysisStatus.succeeded, AnalysisStatus.unable):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="feedback requires a completed observation")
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
    return (
        select(Analysis)
        .where(
            Analysis.user_id == user.id,
            Analysis.cat_id == cat_id,
            Analysis.status == AnalysisStatus.succeeded,
            Analysis.simulated.is_(False),
            Analysis.pain_score.is_not(None),
            Analysis.risk_level.is_not(None),
            Analysis.confidence.is_not(None),
            Analysis.created_at >= utcnow() - timedelta(days=days),
        )
        .order_by(Analysis.created_at.asc())
    )
