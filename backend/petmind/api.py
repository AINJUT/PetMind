import hmac
import hashlib
import base64
import json
from datetime import datetime, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import ValidationError
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session, selectinload

from .ai import get_analysis_provider
from .landmark_preview import predict_preview, preview_capability
from .config import get_settings
from .cleanup import enqueue_storage_deletions
from .database import get_db
from .models import Analysis, AnalysisConsent, AnalysisStatus, Cat, MediaAsset, MediaStatus, ProviderDelivery, Session as AuthSession, UsageScope, User, UserKind, WorkerHeartbeat, utcnow
from .observability import dependency_status, metrics_text
from .rate_limit import analysis_rate_limit, auth_rate_limit, provider_callback_rate_limit
from .provider_auth import verify_provider_callback
from .schemas import (
    LandmarkPreviewIn,
    LandmarkPreviewOut,
    AnalysisCreate,
    AnalysisOut,
    AnalysisPage,
    CapabilityOut,
    CatCreate,
    CatOut,
    CatUpdate,
    ConsentOut,
    ConsentUpdate,
    FeedbackIn,
    FeedbackOut,
    HomeSummaryOut,
    LoginIn,
    MediaCompleteIn,
    MediaOut,
    MediaReserveIn,
    ProviderResultIn,
    ProviderInputOut,
    RefreshIn,
    RegisterIn,
    SessionOut,
    SessionTokensOut,
    TrendOut,
    TrendPoint,
)
from .security import (
    AuthContext,
    create_guest_session,
    current_auth,
    current_user,
    hash_password,
    hash_token,
    issue_session,
    normalize_email,
    rotate_session,
    verify_password,
)
from .services import (
    apply_provider_result,
    create_analysis,
    list_analyses_query,
    owned_analysis,
    owned_cat,
    owned_media,
    reserve_media,
    save_feedback,
    trend_query,
)
from .storage import LocalStorageProvider, get_storage, valid_image_bytes, verify_local_download_token


router = APIRouter(prefix="/api/v1")
internal_router = APIRouter(prefix="/internal/v1")


def token_output(user, auth_session, access_token, refresh_token):
    return SessionTokensOut(
        access_token=access_token,
        refresh_token=refresh_token,
        access_expires_at=auth_session.expires_at,
        refresh_expires_at=auth_session.refresh_expires_at,
        user_id=user.id,
        user_kind=user.kind,
        email=user.email,
    )


def encode_cursor(item: Analysis) -> str:
    raw = json.dumps({"created_at": item.created_at.isoformat(), "id": item.id}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")


def decode_cursor(value: str):
    try:
        padded = value + "=" * (-len(value) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
        return datetime.fromisoformat(payload["created_at"]), payload["id"]
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid cursor")


def verify_internal_token(x_internal_token: Optional[str] = Header(default=None)):
    expected = get_settings().internal_api_token
    if not x_internal_token or not hmac.compare_digest(x_internal_token, expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid internal token")


@router.get("/health")
def health():
    return {"status": "ok", "service": "petmind-api"}


@router.get("/health/live")
def live():
    return {"status": "ok", "service": "petmind-api"}


@router.get("/health/ready")
def ready():
    dependencies = dependency_status()
    if any(value == "unavailable" for value in dependencies.values()):
        raise HTTPException(status_code=503, detail={"status": "not_ready", "dependencies": dependencies})
    return {"status": "ready", "dependencies": dependencies}


@internal_router.get("/workers", dependencies=[Depends(verify_internal_token)])
def worker_status(db: Session = Depends(get_db)):
    return [{
        "worker_id": item.worker_id,
        "role": item.role,
        "started_at": item.started_at,
        "last_seen_at": item.last_seen_at,
        "details": item.details,
    } for item in db.scalars(select(WorkerHeartbeat).order_by(WorkerHeartbeat.role, WorkerHeartbeat.worker_id))]


@internal_router.get("/metrics", response_class=PlainTextResponse, dependencies=[Depends(verify_internal_token)])
def metrics():
    return metrics_text()


@router.get("/capabilities", response_model=CapabilityOut)
def capabilities():
    settings = get_settings()
    return {
        "api_version": "v1",
        "environment": settings.environment,
        "provider": "contract-demo" if settings.analysis_provider == "demo" else "multimodal" if settings.analysis_provider == "multimodal" else settings.provider_name,
        "face_analysis": {
            "status": "reference_configured" if settings.analysis_provider == "multimodal" and settings.multimodal_ready else "reserved",
            "observation": {
                "enabled": settings.analysis_provider == "multimodal",
                "configured": settings.analysis_provider == "multimodal" and settings.multimodal_ready,
                "kind": "multimodal_reference", "clinically_validated": False,
                "external_processing": settings.analysis_provider == "multimodal",
            },
            "landmark_preview": preview_capability(),
            "provider": "contract-demo" if settings.analysis_provider == "demo" else "multimodal" if settings.analysis_provider == "multimodal" else settings.provider_name,
            "contract": "owner-observation-v1" if settings.analysis_provider == "multimodal" else "provider-result-v1",
            "accepted_inputs": ["image/jpeg", "image/png", "image/webp"],
        },
        "medical_boundary": "health_observation_only_not_diagnosis",
    }


@router.post(
    "/sessions/guest",
    response_model=SessionTokensOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(auth_rate_limit)],
)
def create_guest(request: Request, db: Session = Depends(get_db)):
    user, auth_session, access_token, refresh_token = create_guest_session(db, request.headers.get("user-agent"))
    return token_output(user, auth_session, access_token, refresh_token)


@router.post(
    "/auth/register",
    response_model=SessionTokensOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(auth_rate_limit)],
)
def register(body: RegisterIn, request: Request, db: Session = Depends(get_db)):
    email = normalize_email(body.email)
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="email is already registered")
    user = User(kind=UserKind.registered, email=email, password_hash=hash_password(body.password))
    db.add(user)
    db.flush()
    auth_session, access_token, refresh_token = issue_session(db, user, request.headers.get("user-agent"))
    return token_output(user, auth_session, access_token, refresh_token)


@router.post("/auth/login", response_model=SessionTokensOut, dependencies=[Depends(auth_rate_limit)])
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == normalize_email(body.email), User.deleted_at.is_(None)))
    if not user or not user.password_hash or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid email or password")
    auth_session, access_token, refresh_token = issue_session(db, user, request.headers.get("user-agent"))
    return token_output(user, auth_session, access_token, refresh_token)


@router.post("/auth/upgrade", response_model=SessionTokensOut, status_code=status.HTTP_201_CREATED)
def upgrade_guest(
    body: RegisterIn,
    request: Request,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(current_auth),
):
    if auth.user.kind != UserKind.guest:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="account is already registered")
    email = normalize_email(body.email)
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="email is already registered")
    auth.user.kind = UserKind.registered
    auth.user.email = email
    auth.user.password_hash = hash_password(body.password)
    auth.session.revoked_at = utcnow()
    db.flush()
    new_session, access_token, refresh_token = issue_session(db, auth.user, request.headers.get("user-agent"))
    return token_output(auth.user, new_session, access_token, refresh_token)


@router.post("/sessions/refresh", response_model=SessionTokensOut, dependencies=[Depends(auth_rate_limit)])
def refresh_session(body: RefreshIn, request: Request, db: Session = Depends(get_db)):
    user, auth_session, access_token, refresh_token = rotate_session(db, body.refresh_token, request.headers.get("user-agent"))
    return token_output(user, auth_session, access_token, refresh_token)


@router.get("/sessions", response_model=List[SessionOut])
def list_sessions(db: Session = Depends(get_db), auth: AuthContext = Depends(current_auth)):
    return list(
        db.scalars(
            select(AuthSession)
            .where(AuthSession.user_id == auth.user.id, AuthSession.revoked_at.is_(None))
            .order_by(AuthSession.created_at.desc())
        )
    )


@router.delete("/sessions/current", status_code=status.HTTP_204_NO_CONTENT)
def logout_current(db: Session = Depends(get_db), auth: AuthContext = Depends(current_auth)):
    auth.session.revoked_at = utcnow()
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_session(session_id: str, db: Session = Depends(get_db), auth: AuthContext = Depends(current_auth)):
    target = db.scalar(select(AuthSession).where(AuthSession.id == session_id, AuthSession.user_id == auth.user.id))
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="session not found")
    target.revoked_at = utcnow()
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me/consents", response_model=ConsentOut)
def get_consents(user: User = Depends(current_user)):
    return user


@router.patch("/me/consents", response_model=ConsentOut)
def update_consents(body: ConsentUpdate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    user.training_consent = body.training_consent
    user.training_consent_at = utcnow() if body.training_consent else None
    if not body.training_consent:
        db.execute(
            update(MediaAsset)
            .where(MediaAsset.user_id == user.id, MediaAsset.usage_scope == UsageScope.training_opt_in)
            .values(usage_scope=UsageScope.analysis_only)
        )
    db.commit()
    db.refresh(user)
    return user


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    x_confirm_delete: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    if x_confirm_delete != "DELETE":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="X-Confirm-Delete: DELETE is required")
    media_items = list(db.scalars(select(MediaAsset).where(MediaAsset.user_id == user.id)))
    enqueue_storage_deletions(db, media_items)
    db.delete(user)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/cats", response_model=CatOut, status_code=status.HTTP_201_CREATED)
def create_cat(body: CatCreate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    cat = Cat(user_id=user.id, **body.model_dump())
    db.add(cat)
    db.commit()
    db.refresh(cat)
    return cat


@router.get("/cats", response_model=List[CatOut])
def list_cats(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return list(db.scalars(select(Cat).where(Cat.user_id == user.id).order_by(Cat.created_at.asc())))


@router.get("/cats/{cat_id}", response_model=CatOut)
def get_cat(cat_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return owned_cat(db, user, cat_id)


@router.patch("/cats/{cat_id}", response_model=CatOut)
def update_cat(cat_id: str, body: CatUpdate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    cat = owned_cat(db, user, cat_id)
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(cat, key, value)
    db.commit()
    db.refresh(cat)
    return cat


@router.delete("/cats/{cat_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_cat(cat_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    cat = owned_cat(db, user, cat_id)
    enqueue_storage_deletions(db, list(db.scalars(select(MediaAsset).where(MediaAsset.cat_id == cat.id))))
    db.delete(cat)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/media/reservations", response_model=MediaOut, status_code=status.HTTP_201_CREATED)
def create_media_reservation(body: MediaReserveIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    media, raw_upload_token = reserve_media(db, user, body)
    output = MediaOut.model_validate(media)
    output.upload = get_storage().upload_descriptor(media, raw_upload_token)
    return output


@router.get("/media/{media_id}", response_model=MediaOut)
def get_media(media_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return owned_media(db, user, media_id)


@router.put("/media/{media_id}/content", response_model=MediaOut)
async def upload_local_media(media_id: str, upload_token: str, request: Request, db: Session = Depends(get_db)):
    media = db.get(MediaAsset, media_id)
    if not media or not media.upload_token_hash or not hmac.compare_digest(media.upload_token_hash, hash_token(upload_token)):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="upload reservation not found")
    storage = get_storage()
    if not isinstance(storage, LocalStorageProvider):
        raise HTTPException(status_code=status.HTTP_405_METHOD_NOT_ALLOWED, detail="use the presigned object-storage URL")
    if media.status == MediaStatus.uploaded:
        return media
    if request.headers.get("content-type", "").split(";", 1)[0].lower() != media.content_type:
        raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="content type does not match reservation")
    target = storage.path_for(media)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".upload")
    digest = hashlib.sha256()
    written = 0
    try:
        with temporary.open("wb") as output:
            async for chunk in request.stream():
                written += len(chunk)
                if written > media.byte_size or written > 8 * 1024 * 1024:
                    raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="uploaded content is too large")
                digest.update(chunk)
                output.write(chunk)
        if written != media.byte_size or digest.hexdigest() != media.sha256:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="uploaded content size or sha256 does not match reservation")
        if not valid_image_bytes(temporary.read_bytes(), media.content_type):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="uploaded content is not a supported image")
        temporary.replace(target)
    finally:
        if temporary.exists():
            temporary.unlink()
    media.status = MediaStatus.uploaded
    media.uploaded_at = utcnow()
    media.upload_token_hash = None
    db.commit()
    db.refresh(media)
    return media


@router.post("/media/{media_id}/complete", response_model=MediaOut)
def complete_presigned_media(media_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    media = owned_media(db, user, media_id)
    if media.status == MediaStatus.deleted:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="media was deleted")
    if not get_storage().verify_uploaded(media):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="object storage upload is not complete or does not match")
    media.status = MediaStatus.uploaded
    media.uploaded_at = utcnow()
    media.upload_token_hash = None
    db.commit()
    db.refresh(media)
    return media


@router.post("/media/{media_id}/landmarks", response_model=LandmarkPreviewOut,
             dependencies=[Depends(analysis_rate_limit)])
def preview_media_landmarks(media_id: str, body: LandmarkPreviewIn, db: Session = Depends(get_db),
                            user: User = Depends(current_user)):
    media = owned_media(db, user, media_id)
    if media.status != MediaStatus.uploaded:
        raise HTTPException(409, "照片尚未上传或已删除")
    consent = db.scalar(select(AnalysisConsent).where(
        AnalysisConsent.media_id == media.id, AnalysisConsent.user_id == user.id,
        AnalysisConsent.revoked_at.is_(None)))
    if not consent:
        raise HTTPException(409, "需要有效的照片分析授权")
    return predict_preview(media, body.box)


@router.delete("/media/{media_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_media(media_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    media = owned_media(db, user, media_id)
    linked = db.scalar(select(Analysis.id).where(Analysis.media_id == media.id).limit(1))
    if linked:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="delete the linked analysis before deleting its media")
    enqueue_storage_deletions(db, [media])
    media.status = MediaStatus.deleted
    media.deleted_at = utcnow()
    media.upload_token_hash = None
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/analyses",
    response_model=AnalysisOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(analysis_rate_limit)],
)
def submit_analysis(body: AnalysisCreate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return create_analysis(db, user, body, get_analysis_provider())


@router.get("/analyses", response_model=AnalysisPage)
def list_analyses(
    cat_id: Optional[str] = None,
    analysis_status: Optional[AnalysisStatus] = Query(default=None, alias="status"),
    cursor: Optional[str] = None,
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    if cat_id:
        owned_cat(db, user, cat_id)
    query = list_analyses_query(user, cat_id, analysis_status)
    if cursor:
        cursor_time, cursor_id = decode_cursor(cursor)
        query = query.where(
            or_(Analysis.created_at < cursor_time, and_(Analysis.created_at == cursor_time, Analysis.id < cursor_id))
        )
    items = list(db.scalars(query.limit(limit + 1)))
    next_cursor = encode_cursor(items[limit - 1]) if len(items) > limit else None
    return AnalysisPage(items=items[:limit], next_cursor=next_cursor)


@router.get("/analyses/{analysis_id}", response_model=AnalysisOut)
def get_analysis(analysis_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return owned_analysis(db, user, analysis_id)


@router.delete("/analyses/{analysis_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_analysis(analysis_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    analysis = owned_analysis(db, user, analysis_id)
    db.delete(analysis)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/analyses/{analysis_id}/feedback", response_model=FeedbackOut)
def put_feedback(
    analysis_id: str,
    body: FeedbackIn,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    return save_feedback(db, owned_analysis(db, user, analysis_id), body)


@router.get("/cats/{cat_id}/trend", response_model=TrendOut)
def get_trend(
    cat_id: str,
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    if days not in (7, 30, 90):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="days must be 7, 30 or 90")
    owned_cat(db, user, cat_id)
    analyses = list(db.scalars(trend_query(user, cat_id, days)))
    return TrendOut(
        cat_id=cat_id,
        days=days,
        points=[
            TrendPoint(
                analysis_id=item.id,
                observed_at=item.created_at,
                pain_score=item.pain_score,
                risk_level=item.risk_level,
                confidence=item.confidence,
            )
            for item in analyses
        ],
    )


@router.get("/cats/{cat_id}/home-summary", response_model=HomeSummaryOut)
def get_home_summary(cat_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    owned_cat(db, user, cat_id)
    terminal = (AnalysisStatus.succeeded, AnalysisStatus.unable)
    latest = db.scalar(
        select(Analysis)
        .options(selectinload(Analysis.fgs), selectinload(Analysis.feedback))
        .where(Analysis.user_id == user.id, Analysis.cat_id == cat_id, Analysis.status.in_(terminal))
        .order_by(Analysis.created_at.desc())
        .limit(1)
    )
    today = utcnow().date()
    successful = list(
        db.scalars(
            select(Analysis.created_at).where(
                Analysis.user_id == user.id,
                Analysis.cat_id == cat_id,
                Analysis.status.in_(terminal),
                Analysis.created_at >= utcnow().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=6),
            )
        )
    )
    total = db.scalar(
        select(func.count()).select_from(Analysis).where(
            Analysis.user_id == user.id, Analysis.cat_id == cat_id, Analysis.status.in_(terminal)
        )
    )
    observed_dates = {value.date() for value in successful}
    return HomeSummaryOut(
        cat_id=cat_id,
        observed_today=today in observed_dates,
        latest_analysis=latest,
        total_observations=total or 0,
        observed_days_last_7=len(observed_dates),
    )


@internal_router.get(
    "/analyses/{analysis_id}/input",
    response_model=ProviderInputOut,
    dependencies=[Depends(verify_internal_token)],
)
def get_provider_input(analysis_id: str, db: Session = Depends(get_db)):
    analysis = db.scalar(
        select(Analysis).where(Analysis.id == analysis_id)
    )
    if not analysis:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="analysis not found")
    media = db.get(MediaAsset, analysis.media_id)
    if not media or media.status != MediaStatus.uploaded:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="analysis media is unavailable")
    settings = get_settings()
    return ProviderInputOut(
        analysis_id=analysis.id,
        provider=analysis.provider,
        media={
            "id": media.id,
            "content_type": media.content_type,
            "byte_size": media.byte_size,
            "sha256": media.sha256,
            "download": get_storage().download_descriptor(media),
        },
        result_contract=settings.provider_contract_version,
        callback_url="{}/internal/v1/analyses/{}/result".format(settings.public_api_base_url.rstrip("/"), analysis.id),
    )


@internal_router.get("/media/{media_id}/content")
def download_local_media(media_id: str, expires: int, download_token: str, db: Session = Depends(get_db)):
    if not verify_local_download_token(media_id, expires, download_token):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid or expired download token")
    media = db.get(MediaAsset, media_id)
    storage = get_storage()
    if not media or media.status != MediaStatus.uploaded or not isinstance(storage, LocalStorageProvider):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="media not found")
    return FileResponse(storage.path_for(media), media_type=media.content_type, filename=media.id)


@internal_router.post(
    "/analyses/{analysis_id}/result",
    response_model=AnalysisOut,
    dependencies=[Depends(provider_callback_rate_limit)],
)
async def receive_provider_result(
    analysis_id: str,
    request: Request,
    x_provider_id: Optional[str] = Header(default=None, alias="X-Provider-Id"),
    x_provider_key_id: Optional[str] = Header(default=None, alias="X-Provider-Key-Id"),
    x_provider_timestamp: Optional[str] = Header(default=None, alias="X-Provider-Timestamp"),
    x_provider_delivery: Optional[str] = Header(default=None, alias="X-Provider-Delivery"),
    x_provider_signature: Optional[str] = Header(default=None, alias="X-Provider-Signature"),
    x_internal_token: Optional[str] = Header(default=None, alias="X-Internal-Token"),
    db: Session = Depends(get_db),
):
    raw = await request.body()
    settings = get_settings()
    legacy_development_callback = (
        settings.environment == "test"
        and x_internal_token
        and hmac.compare_digest(x_internal_token, settings.internal_api_token)
    )
    if not legacy_development_callback:
        if not all((x_provider_id, x_provider_key_id, x_provider_timestamp, x_provider_delivery, x_provider_signature)):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="signed provider headers are required")
        verify_provider_callback(
            x_provider_id, x_provider_key_id, x_provider_timestamp,
            x_provider_delivery, raw, x_provider_signature
        )
    try:
        body = ProviderResultIn.model_validate_json(raw)
    except ValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=exc.errors(include_context=False))
    analysis = db.scalar(
        select(Analysis).options(selectinload(Analysis.fgs), selectinload(Analysis.feedback)).where(Analysis.id == analysis_id).with_for_update()
    )
    if not analysis:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="analysis not found")
    if legacy_development_callback:
        return apply_provider_result(db, analysis, body)
    if analysis.provider != x_provider_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="provider does not own this analysis")
    digest = hashlib.sha256(raw).hexdigest()
    existing = db.scalar(
        select(ProviderDelivery).where(
            ProviderDelivery.provider == x_provider_id,
            ProviderDelivery.delivery_id == x_provider_delivery,
        )
    )
    if existing:
        if existing.analysis_id != analysis.id or existing.payload_sha256 != digest:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="provider delivery id was reused")
        return analysis
    db.add(
        ProviderDelivery(
            analysis_id=analysis.id,
            provider=x_provider_id,
            delivery_id=x_provider_delivery,
            payload_sha256=digest,
        )
    )
    return apply_provider_result(db, analysis, body)
