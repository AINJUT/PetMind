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

from .ai import get_analysis_provider, local_vision_capability
from .ai.multimodal import PROMPT_VERSION
from .landmark_preview import predict_preview, preview_capability
from .config import get_settings, resolve_analysis_provider
from .cleanup import enqueue_storage_deletions
from .database import get_db
from .models import Analysis, AnalysisConsent, AnalysisStatus, Cat, MediaAsset, MediaStatus, ProviderDelivery, RiskLevel, Session as AuthSession, TelemetryEvent, UsageScope, User, UserKind, WorkerHeartbeat, utcnow
from .observability import dependency_status, metrics_text
from .rate_limit import analysis_rate_limit, auth_rate_limit, provider_callback_rate_limit
from .provider_auth import verify_provider_callback
from .schemas import (
    LandmarkPreviewByMediaIn,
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
    HomeSummaryListOut,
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
    QualityGateOut,
    TelemetryEventIn,
    TelemetryEventOut,
    TelemetrySummaryOut,
    TELEMETRY_EVENT_NAMES,
    BaselineOut,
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
from .quality_gate import inspect_image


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
    effective = resolve_analysis_provider(settings)
    local_cap = local_vision_capability(manifest_path=settings.local_pain_manifest_path or None)
    if effective == "local":
        provider_label = "local-vision"
        simulated = False
        model_version = local_cap.get("model_version")
        dataset_version = local_cap.get("dataset_version")
        device = local_cap.get("device")
        detector_loaded = bool(local_cap.get("detector_loaded"))
        landmark_loaded = bool(local_cap.get("landmark_loaded"))
        pain_model_loaded = bool(local_cap.get("pain_model_loaded"))
        pain_model_tier = local_cap.get("pain_model_tier") or "v1-ensemble"
        summary = local_cap.get("summary")
        face_status = "local_ready"
        contract = "local-vision-v1"
        obs_block = {
            "enabled": True,
            "configured": True,
            "kind": "local_vision",
            "clinically_validated": False,
            "automatic_face_detection": True,
            "automatic_landmarks": True,
            "external_processing": False,
        }
    elif effective == "multimodal":
        provider_label = "multimodal"
        simulated = False
        model_version = settings.multimodal_model or None
        dataset_version = None
        device = "cloud"
        detector_loaded = False
        landmark_loaded = bool(preview_capability().get("available"))
        pain_model_loaded = bool(settings.multimodal_ready)
        pain_model_tier = "multimodal"
        summary = (
            f"云端多模态视觉服务已配置（{settings.multimodal_model}）"
            if settings.multimodal_ready
            else "云端多模态视觉服务待配置"
        )
        face_status = "reference_configured" if settings.multimodal_ready else "reserved"
        contract = PROMPT_VERSION
        obs_block = {
            "enabled": True,
            "configured": settings.multimodal_ready,
            "kind": "multimodal_reference",
            "clinically_validated": False,
            "automatic_face_detection": True,
            "automatic_landmarks": True,
            "external_processing": True,
        }
    elif effective == "demo":
        provider_label = "contract-demo"
        simulated = True
        model_version = "contract-demo-v1"
        dataset_version = "synthetic-contract-v1"
        device = "cpu"
        detector_loaded = False
        landmark_loaded = bool(preview_capability().get("available"))
        pain_model_loaded = False
        pain_model_tier = "demo"
        summary = "当前为流程演示模式（contract-demo），不读取图像像素"
        face_status = "reserved"
        contract = "provider-result-v1"
        obs_block = {
            "enabled": False,
            "configured": False,
            "kind": "multimodal_reference",
            "clinically_validated": False,
            "automatic_face_detection": True,
            "automatic_landmarks": True,
            "external_processing": False,
        }
    else:
        provider_label = settings.provider_name
        simulated = False
        model_version = None
        dataset_version = None
        device = "remote"
        detector_loaded = False
        landmark_loaded = bool(preview_capability().get("available"))
        pain_model_loaded = False
        pain_model_tier = "reserved"
        summary = f"外部回调识别服务（{settings.provider_name}）"
        face_status = "reserved"
        contract = "provider-result-v1"
        obs_block = {
            "enabled": False,
            "configured": False,
            "kind": "multimodal_reference",
            "clinically_validated": False,
            "automatic_face_detection": True,
            "automatic_landmarks": True,
            "external_processing": False,
        }

    return {
        "api_version": "v1",
        "browse_only": settings.local_browse_only,
        "environment": settings.environment,
        "provider": provider_label,
        "simulated": simulated,
        "model_version": model_version,
        "dataset_version": dataset_version,
        "device": device,
        "detector_loaded": detector_loaded,
        "landmark_loaded": landmark_loaded,
        "pain_model_loaded": pain_model_loaded,
        "pain_model_tier": pain_model_tier,
        "summary": summary,
        "face_analysis": {
            "status": face_status,
            "observation": obs_block,
            "landmark_preview": preview_capability(),
            "provider": provider_label,
            "contract": contract,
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
    if get_settings().pilot_enabled and not body.invite_code:raise HTTPException(403,'pilot_invitation_required')
    user = User(kind=UserKind.registered, email=email, password_hash=hash_password(body.password))
    db.add(user)
    db.flush()
    if get_settings().pilot_enabled:
        from .pilot_access import claim_invite
        claim_invite(db,user,body.invite_code,utcnow())
    auth_session, access_token, refresh_token = issue_session(db, user, request.headers.get("user-agent"))
    return token_output(user, auth_session, access_token, refresh_token)


@router.post("/auth/login", response_model=SessionTokensOut, dependencies=[Depends(auth_rate_limit)])
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == normalize_email(body.email), User.deleted_at.is_(None)))
    if not user or not user.password_hash or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid email or password")
    auth_session, access_token, refresh_token = issue_session(db, user, request.headers.get("user-agent"))
    return token_output(user, auth_session, access_token, refresh_token)


@router.post(
    "/auth/upgrade",
    response_model=SessionTokensOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(auth_rate_limit)],
)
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
    if get_settings().pilot_enabled and not body.invite_code:raise HTTPException(403,'pilot_invitation_required')
    auth.user.kind = UserKind.registered
    auth.user.email = email
    if get_settings().pilot_enabled:
        from .pilot_access import claim_invite
        claim_invite(db,auth.user,body.invite_code,utcnow())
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
        from .retention import withdraw_training
        withdraw_training(db,user,utcnow())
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
    from .models import PilotInvite,TrainingSample
    for invite in db.scalars(select(PilotInvite).where(PilotInvite.user_id==user.id)):
        invite.email='deleted-'+invite.id+'@invalid';invite.token_hash=hashlib.sha256(invite.id.encode()).hexdigest();invite.user_id=None
    db.execute(update(TrainingSample).where(TrainingSample.user_id==user.id).values(user_id=None,annotation=None,state='revoked'))
    from .pilot_jobs import cancel_for_deletion
    cancel_for_deletion(db,list(db.scalars(select(Analysis).where(Analysis.user_id==user.id))))
    db.delete(user)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/events", response_model=TelemetryEventOut, status_code=status.HTTP_201_CREATED)
def track_event(body: TelemetryEventIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if body.cat_id:
        owned_cat(db, user, body.cat_id)
    if body.analysis_id:
        analysis = owned_analysis(db, user, body.analysis_id)
        if body.cat_id and analysis.cat_id != body.cat_id:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="analysis does not belong to cat_id")
    event = TelemetryEvent(
        user_id=user.id,
        cat_id=body.cat_id,
        analysis_id=body.analysis_id,
        event_name=body.event_name,
        event_metadata=body.metadata,
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    return event


@router.get("/events/summary", response_model=TelemetrySummaryOut)
def event_summary(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.execute(
        select(TelemetryEvent.event_name, func.count(TelemetryEvent.id))
        .where(TelemetryEvent.user_id == user.id)
        .group_by(TelemetryEvent.event_name)
    ).all()
    counts = {name: 0 for name in TELEMETRY_EVENT_NAMES}
    counts.update({name: count for name, count in rows})
    weekly_valid = db.scalar(
        select(func.count()).select_from(Analysis).where(
            Analysis.user_id == user.id,
            Analysis.status == AnalysisStatus.succeeded,
            Analysis.simulated.is_(False),
            Analysis.quality_score >= 60,
            Analysis.pain_score.is_not(None),
            Analysis.risk_level.in_((RiskLevel.low, RiskLevel.medium, RiskLevel.high)),
            Analysis.created_at >= utcnow() - timedelta(days=7),
        )
    )
    return TelemetrySummaryOut(counts=counts, weekly_valid_health_observations=weekly_valid or 0)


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
    if cat.birth_date is None and cat.age_months is None:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="birth_date or age_months is required")
    db.commit()
    db.refresh(cat)
    return cat


@router.delete("/cats/{cat_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_cat(cat_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    cat = owned_cat(db, user, cat_id)
    enqueue_storage_deletions(db, list(db.scalars(select(MediaAsset).where(MediaAsset.cat_id == cat.id))))
    from .pilot_jobs import cancel_for_deletion
    cancel_for_deletion(db,list(db.scalars(select(Analysis).where(Analysis.cat_id==cat.id))))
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


@router.post("/media/quality-check", response_model=QualityGateOut, dependencies=[Depends(analysis_rate_limit)])
async def quality_check(request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Run the local, deterministic pre-analysis image quality gate.

    The endpoint accepts either raw image bytes (``Content-Type: image/*``), a
    JSON ``{"media_id": "..."}`` reference to an uploaded image, or JSON
    ``{"image_base64": "..."}`` for clients that cannot send raw bytes.
    """
    content_type = request.headers.get("content-type", "").split(";", 1)[0].lower()
    raw: bytes
    if content_type == "application/json":
        try:
            payload = await request.json()
        except (ValueError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="invalid quality-check JSON") from exc
        media_id = payload.get("media_id") if isinstance(payload, dict) else None
        if media_id:
            media = owned_media(db, user, media_id)
            if media.status != MediaStatus.uploaded:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="media upload is not complete")
            try:
                raw = get_storage().read_bytes(media)
            except Exception as exc:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="media cannot be read") from exc
        elif isinstance(payload, dict) and isinstance(payload.get("image_base64"), str):
            try:
                raw = base64.b64decode(payload["image_base64"], validate=True)
            except (ValueError, TypeError) as exc:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="invalid image_base64") from exc
        else:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="media_id or image_base64 is required")
    else:
        raw = await request.body()
    if not raw:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="image bytes are required")
    if len(raw) > 8 * 1024 * 1024:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="image is too large")
    return QualityGateOut(**inspect_image(raw).as_dict())


@router.get("/media/{media_id}/image")
def get_media_image(media_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    media = owned_media(db, user, media_id)
    from .security import as_aware
    if media.expires_at and as_aware(media.expires_at)<=utcnow():raise HTTPException(410,'image_expired')
    if media.status != MediaStatus.uploaded:
        raise HTTPException(409, "照片尚未上传完成")
    try:
        raw = get_storage().read_bytes(media)
    except Exception as exc:
        raise HTTPException(409, "照片无法读取") from exc
    if (len(raw) != media.byte_size or not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), media.sha256)
            or not valid_image_bytes(raw, media.content_type)):
        raise HTTPException(409, "照片校验失败")
    return Response(raw, media_type=media.content_type,
                    headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@router.put("/media/{media_id}/content", response_model=MediaOut)
async def upload_local_media(media_id: str, upload_token: str, request: Request, db: Session = Depends(get_db)):
    media = db.get(MediaAsset, media_id)
    if not media or not media.upload_token_hash or not hmac.compare_digest(media.upload_token_hash, hash_token(upload_token)):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="upload reservation not found")
    from .security import as_aware
    if media.status!=MediaStatus.reserved or as_aware(media.created_at)+timedelta(seconds=900)<=utcnow() or (media.expires_at and as_aware(media.expires_at)<=utcnow()):
        raise HTTPException(410,"upload reservation expired")
    storage = get_storage()
    if not isinstance(storage, LocalStorageProvider):
        raise HTTPException(status_code=status.HTTP_405_METHOD_NOT_ALLOWED, detail="use the presigned object-storage URL")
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
        valid=db.execute(update(MediaAsset).where(MediaAsset.id==media.id,MediaAsset.status==MediaStatus.reserved,MediaAsset.upload_token_hash==hash_token(upload_token),MediaAsset.created_at>utcnow()-timedelta(seconds=900),or_(MediaAsset.expires_at.is_(None),MediaAsset.expires_at>utcnow())).values(status=MediaStatus.uploaded).execution_options(synchronize_session=False))
        if not valid.rowcount:raise HTTPException(410,"upload reservation expired")
        temporary.replace(target)
    finally:
        if temporary.exists():
            temporary.unlink()
    media.status = MediaStatus.uploaded
    media.uploaded_at = media.uploaded_at or utcnow()
    if get_settings().pilot_enabled:
        from .retention import schedule_retention
        schedule_retention(db,media,media.uploaded_at)
    media.upload_token_hash = None
    db.commit()
    db.refresh(media)
    return media


@router.post("/media/{media_id}/complete", response_model=MediaOut)
def complete_presigned_media(media_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    media = owned_media(db, user, media_id)
    from .security import as_aware
    now = utcnow()
    if media.status == MediaStatus.deleted:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="media was deleted")
    if media.expires_at and as_aware(media.expires_at) <= now:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="image_expired")
    if media.status == MediaStatus.reserved and as_aware(media.created_at) + timedelta(seconds=900) <= now:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="upload reservation expired")
    user_id = user.id
    initial_status = media.status
    verify_target = MediaAsset(
        id=media.id,
        user_id=media.user_id,
        cat_id=media.cat_id,
        object_key=media.object_key,
        content_type=media.content_type,
        byte_size=media.byte_size,
        sha256=media.sha256,
    )
    # Release read transaction before potentially slow storage verification I/O
    # so concurrent deletes/expiries are observed atomically below.
    db.rollback()
    if not get_storage().verify_uploaded(verify_target):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="object storage upload is not complete or does not match")
    completed_at = utcnow()
    if initial_status == MediaStatus.reserved:
        updated = db.execute(
            update(MediaAsset)
            .where(
                MediaAsset.id == media_id,
                MediaAsset.user_id == user_id,
                MediaAsset.status == MediaStatus.reserved,
                MediaAsset.created_at > completed_at - timedelta(seconds=900),
                or_(MediaAsset.expires_at.is_(None), MediaAsset.expires_at > completed_at),
            )
            .values(
                status=MediaStatus.uploaded,
                uploaded_at=completed_at,
                upload_token_hash=None,
            )
            .execution_options(synchronize_session=False)
        )
        if not updated.rowcount:
            db.rollback()
            current = db.get(MediaAsset, media_id)
            if not current or current.user_id != user_id:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="media not found")
            if current.status == MediaStatus.deleted:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="media was deleted")
            if current.expires_at and as_aware(current.expires_at) <= completed_at:
                raise HTTPException(status_code=status.HTTP_410_GONE, detail="image_expired")
            if current.status == MediaStatus.uploaded:
                return current
            raise HTTPException(status_code=status.HTTP_410_GONE, detail="upload reservation expired")
        current = db.get(MediaAsset, media_id)
        if get_settings().pilot_enabled and current is not None:
            from .retention import schedule_retention
            schedule_retention(db, current, current.uploaded_at)
        db.commit()
        db.refresh(current)
        return current
    current = db.get(MediaAsset, media_id)
    if not current or current.user_id != user_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="media not found")
    if current.status == MediaStatus.deleted:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="media was deleted")
    if current.expires_at and as_aware(current.expires_at) <= completed_at:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="image_expired")
    return current


@router.post("/media/{media_id}/landmarks", response_model=LandmarkPreviewOut,
             dependencies=[Depends(analysis_rate_limit)])
def preview_media_landmarks(media_id: str, body: LandmarkPreviewIn, db: Session = Depends(get_db),
                            user: User = Depends(current_user)):
    media = owned_media(db, user, media_id)
    from .security import as_aware
    if media.expires_at and as_aware(media.expires_at)<=utcnow():raise HTTPException(410,'image_expired')
    if media.status != MediaStatus.uploaded:
        raise HTTPException(409, "照片尚未上传或已删除")
    consent = db.scalar(select(AnalysisConsent).where(
        AnalysisConsent.media_id == media.id, AnalysisConsent.user_id == user.id,
        AnalysisConsent.revoked_at.is_(None)))
    if not consent:
        raise HTTPException(409, "需要有效的照片分析授权")
    return predict_preview(media, body.box)


@router.post("/landmarks/preview", response_model=LandmarkPreviewOut,
             dependencies=[Depends(analysis_rate_limit)])
def preview_landmarks_alias(body: LandmarkPreviewByMediaIn, db: Session = Depends(get_db),
                            user: User = Depends(current_user)):
    return preview_media_landmarks(body.media_id, LandmarkPreviewIn(box=body.box), db=db, user=user)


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
    from .pilot_jobs import expire_overdue
    if expire_overdue(db,utcnow()):db.commit()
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
    analysis=owned_analysis(db,user,analysis_id)
    from .pilot_jobs import expire_overdue
    if expire_overdue(db,utcnow(),analysis_id):db.commit();db.refresh(analysis)
    return analysis


@router.get("/analyses/{analysis_id}/export")
def export_model_observation(analysis_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    analysis = owned_analysis(db, user, analysis_id)
    if analysis.simulated or analysis.status not in (AnalysisStatus.succeeded, AnalysisStatus.unable) or not analysis.observation:
        raise HTTPException(status_code=409, detail="no completed model observation to export")
    media = db.get(MediaAsset, analysis.media_id)
    return {"schema_version": "petmind.backend_observation.v1", "source": "model_unvalidated",
            "clinical_validation": False,
            "image": {"media_id": analysis.media_id, "sha256": media.sha256 if media else None},
            "analysis": AnalysisOut.model_validate(analysis).model_dump(mode="json")}


@router.delete("/analyses/{analysis_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_analysis(analysis_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    analysis = owned_analysis(db, user, analysis_id)
    from .pilot_jobs import cancel_for_deletion
    cancel_for_deletion(db,[analysis])
    media=db.get(MediaAsset,analysis.media_id)
    if media:
        enqueue_storage_deletions(db,[media])
        media.status=MediaStatus.deleted
        media.deleted_at=utcnow()
        media.upload_token_hash=None
        db.execute(update(Analysis).where(Analysis.media_id==media.id).values(image_expired=True))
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


def _individual_baseline(db: Session, user: User, cat_id: str) -> BaselineOut:
    valid = list(db.scalars(
        select(Analysis).where(
            Analysis.user_id == user.id,
            Analysis.cat_id == cat_id,
            Analysis.status == AnalysisStatus.succeeded,
            Analysis.simulated.is_(False),
            Analysis.quality_score >= 60,
            Analysis.risk_level == RiskLevel.low,
            Analysis.pain_score.is_not(None),
        ).order_by(Analysis.created_at.asc())
    ))
    count = len(valid)
    if count < 10:
        return BaselineOut(
            ready=False,
            valid_low_risk_count=count,
            mean_pain_score=None,
            status="collecting",
            message="已积累 {}/10 次高质量低风险记录，达到 10 次后自动建立个体基线".format(count),
        )
    mean = sum((item.pain_score for item in valid), start=0) / count
    latest = valid[-1].pain_score
    delta = latest - mean
    elevated = delta > 0
    return BaselineOut(
        ready=True,
        valid_low_risk_count=count,
        mean_pain_score=mean,
        latest_pain_score=latest,
        deviation_delta=delta,
        status="elevated" if elevated else "normal",
        message=(
            "本次有效观察高于该猫历史低风险均值，建议结合连续记录关注变化。"
            if elevated else "本次有效观察未高于该猫历史低风险均值。"
        ),
    )


@router.get("/cats/{cat_id}/trends", response_model=TrendOut)
@router.get("/cats/{cat_id}/trend", response_model=TrendOut, include_in_schema=False)
def get_trend(
    cat_id: str,
    days: int = Query(default=30, ge=0, le=365),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    if days not in (0, 7, 30, 90):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="days must be 0 (all), 7, 30 or 90")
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
        baseline=_individual_baseline(db, user, cat_id),
    )


def _home_summary_for_cat(db: Session, user: User, cat: Cat) -> HomeSummaryOut:
    cat_id = cat.id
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
    recent = list(db.scalars(trend_query(user, cat_id, 7)))
    return HomeSummaryOut(
        cat_id=cat_id,
        cat=cat,
        observed_today=today in observed_dates,
        today_risk_level=latest.risk_level if latest and latest.created_at.date() == today else None,
        latest_observation_at=latest.completed_at if latest else None,
        recent_7d_points=[
            TrendPoint(
                analysis_id=item.id, observed_at=item.created_at, pain_score=item.pain_score,
                risk_level=item.risk_level, confidence=item.confidence,
            ) for item in recent
        ],
        latest_analysis=latest,
        total_observations=total or 0,
        observed_days_last_7=len(observed_dates),
    )


@router.get("/home-summary", response_model=HomeSummaryListOut)
def get_home_summary_all(db: Session = Depends(get_db), user: User = Depends(current_user)):
    cats = list(db.scalars(select(Cat).where(Cat.user_id == user.id).order_by(Cat.created_at.asc())))
    return HomeSummaryListOut(cats=[_home_summary_for_cat(db, user, cat) for cat in cats])


@router.get("/cats/{cat_id}/home-summary", response_model=HomeSummaryOut)
def get_home_summary(cat_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return _home_summary_for_cat(db, user, owned_cat(db, user, cat_id))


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
    from .security import as_aware
    if media.expires_at and as_aware(media.expires_at) <= utcnow():
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="image_expired")
    return FileResponse(
        storage.path_for(media),
        media_type=media.content_type,
        filename=media.id,
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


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


# Pilot administration stays behind the existing internal-token boundary.
from pydantic import BaseModel, Field
from datetime import datetime, timedelta
from decimal import Decimal

class PilotSetupIn(BaseModel):
    starts_at: datetime
    owner_name: str = Field(min_length=1,max_length=100)

class PilotInviteIn(BaseModel):
    email: str = Field(min_length=3,max_length=254)

class PilotClaimIn(BaseModel):
    code: str = Field(min_length=16,max_length=200)

class PilotPauseIn(BaseModel):
    paused: bool = Field(strict=True)
    reason: str = Field(min_length=1,max_length=300)

class PilotReconcileIn(BaseModel):
    analysis_id: str
    actual_cny: Decimal = Field(ge=0,max_digits=14,decimal_places=6)
    evidence: str = Field(min_length=1,max_length=500)

@internal_router.post('/pilot/setup',dependencies=[Depends(verify_internal_token)])
def setup_pilot(body:PilotSetupIn,db:Session=Depends(get_db)):
    from .models import PilotCampaign
    from .security import as_aware
    if db.get(PilotCampaign,'private-pilot'):raise HTTPException(409,'pilot_already_configured')
    if not body.owner_name.strip():raise HTTPException(422,'pilot_owner_required')
    c=PilotCampaign(id='private-pilot',starts_at=as_aware(body.starts_at),ends_at=as_aware(body.starts_at)+timedelta(days=14),owner_name=body.owner_name,paused=True)
    db.add(c);db.commit();return {'configured':True,'paused':True,'ends_at':c.ends_at}

@internal_router.post('/pilot/invites',dependencies=[Depends(verify_internal_token)])
def invite_pilot(body:PilotInviteIn,db:Session=Depends(get_db)):
    from .pilot_access import issue_invite
    code=issue_invite(db,normalize_email(body.email));db.commit();return {'invite_code':code,'email':body.email}

@internal_router.post('/pilot/pause',dependencies=[Depends(verify_internal_token)])
def pause_pilot(body:PilotPauseIn,db:Session=Depends(get_db)):
    from .pilot_access import campaign
    from .security import as_aware
    c=campaign(db);settings=get_settings()
    if not body.paused:
        if not c.owner_name or not c.starts_at or not c.ends_at or not as_aware(c.starts_at)<=utcnow()<as_aware(c.ends_at):raise HTTPException(409,'pilot_window_closed')
        if not settings.pilot_pricing_valid_until or as_aware(settings.pilot_pricing_valid_until)<=utcnow() or not settings.pilot_request_ceiling_cny or not settings.pilot_pricing_version:raise HTTPException(409,'pilot_pricing_not_verified')
        if c.budget_occupied>=c.budget_limit:raise HTTPException(409,'pilot_budget_insufficient')
    c.paused=body.paused;c.pause_reason=body.reason;db.commit();return {'paused':c.paused}

@internal_router.post('/pilot/reconcile',dependencies=[Depends(verify_internal_token)])
def reconcile_pilot(body:PilotReconcileIn,db:Session=Depends(get_db)):
    from .pilot_budget import reconcile_budget
    reconcile_budget(db,body.analysis_id,body.actual_cny,body.evidence);db.commit();return {'reconciled':True}

@router.post('/pilot/claim', dependencies=[Depends(auth_rate_limit)])
def claim_pilot(body:PilotClaimIn,db:Session=Depends(get_db),user:User=Depends(current_user)):
    from .pilot_access import claim_invite
    claim_invite(db,user,body.code,utcnow());db.commit();return {'claimed':True}

@router.get('/pilot')
def pilot_status(db:Session=Depends(get_db),user:User=Depends(current_user)):
    from .models import PilotCampaign,PilotInvite
    from .security import as_aware
    if not get_settings().pilot_enabled:return {'enabled':False}
    c=db.get(PilotCampaign,'private-pilot');member=db.scalar(select(PilotInvite).where(PilotInvite.user_id==user.id))
    if not c:return {'enabled':True,'open':False,'reason':'pilot_not_configured','remaining':0}
    window=bool(c.starts_at and c.ends_at and as_aware(c.starts_at)<=utcnow()<as_aware(c.ends_at))
    remaining=min(max(0,20-member.quota_used),max(0,c.quota_limit-c.quota_used)) if member else 0
    config=get_settings()
    cost_ready=bool(config.pilot_pricing_valid_until and as_aware(config.pilot_pricing_valid_until)>utcnow() and config.pilot_request_ceiling_cny and config.pilot_pricing_version and c.budget_occupied+config.pilot_request_ceiling_cny<=c.budget_limit)
    return {'enabled':True,'open':window and not c.paused and remaining>0 and cost_ready,'invited':member is not None,'remaining':remaining,'ends_at':c.ends_at,'paused':c.paused,'reason':c.pause_reason if c.paused else None}


@internal_router.post('/pilot/retention-run',dependencies=[Depends(verify_internal_token)])
def run_pilot_retention(db:Session=Depends(get_db)):
    from .retention import expire_due_media
    from dataclasses import asdict
    result=expire_due_media(db,utcnow());db.commit();return asdict(result)


@internal_router.get('/pilot/report',dependencies=[Depends(verify_internal_token)])
def get_pilot_report(db:Session=Depends(get_db)):
    from .pilot_metrics import pilot_report
    return pilot_report(db)
