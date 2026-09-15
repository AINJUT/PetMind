import hmac
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from .ai import ReservedAnalysisProvider
from .config import get_settings
from .database import get_db
from .models import Analysis, AnalysisStatus, Cat, MediaAsset, MediaStatus, UsageScope, User, utcnow
from .schemas import (
    AnalysisCreate,
    AnalysisOut,
    CapabilityOut,
    CatCreate,
    CatOut,
    CatUpdate,
    ConsentOut,
    ConsentUpdate,
    FeedbackIn,
    FeedbackOut,
    GuestSessionOut,
    MediaCompleteIn,
    MediaOut,
    MediaReserveIn,
    ProviderResultIn,
    TrendOut,
    TrendPoint,
)
from .security import create_guest_session, current_user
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


router = APIRouter(prefix="/api/v1")
internal_router = APIRouter(prefix="/internal/v1")
provider = ReservedAnalysisProvider()


def verify_internal_token(x_internal_token: Optional[str] = Header(default=None)):
    expected = get_settings().internal_api_token
    if not x_internal_token or not hmac.compare_digest(x_internal_token, expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid internal token")


@router.get("/health")
def health():
    return {"status": "ok", "service": "petmind-api"}


@router.get("/capabilities", response_model=CapabilityOut)
def capabilities():
    return {
        "api_version": "v1",
        "face_analysis": {
            "status": "reserved",
            "provider": "reserved",
            "contract": "provider-result-v1",
            "accepted_inputs": ["image/jpeg", "image/png", "image/webp"],
        },
        "medical_boundary": "health_observation_only_not_diagnosis",
    }


@router.post("/sessions/guest", response_model=GuestSessionOut, status_code=status.HTTP_201_CREATED)
def create_guest(db: Session = Depends(get_db)):
    user, auth_session, raw_token = create_guest_session(db)
    return GuestSessionOut(access_token=raw_token, expires_at=auth_session.expires_at, user_id=user.id)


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
    db.delete(cat)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/media/reservations", response_model=MediaOut, status_code=status.HTTP_201_CREATED)
def create_media_reservation(body: MediaReserveIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    media = reserve_media(db, user, body)
    output = MediaOut.model_validate(media)
    output.upload = {"status": "reserved", "method": "PUT", "url": None, "note": "object storage adapter not configured"}
    return output


@router.get("/media/{media_id}", response_model=MediaOut)
def get_media(media_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return owned_media(db, user, media_id)


@internal_router.post(
    "/media/{media_id}/complete",
    response_model=MediaOut,
    dependencies=[Depends(verify_internal_token)],
)
def complete_media(media_id: str, body: MediaCompleteIn, db: Session = Depends(get_db)):
    media = db.get(MediaAsset, media_id)
    if not media:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="media not found")
    if media.status == MediaStatus.deleted:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="media was deleted")
    media.sha256 = body.sha256.lower()
    media.status = MediaStatus.uploaded
    db.commit()
    db.refresh(media)
    return media


@router.post("/analyses", response_model=AnalysisOut, status_code=status.HTTP_202_ACCEPTED)
def submit_analysis(body: AnalysisCreate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return create_analysis(db, user, body, provider)


@router.get("/analyses", response_model=List[AnalysisOut])
def list_analyses(
    cat_id: Optional[str] = None,
    analysis_status: Optional[AnalysisStatus] = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    if cat_id:
        owned_cat(db, user, cat_id)
    return list(db.scalars(list_analyses_query(user, cat_id, analysis_status).limit(limit)))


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


@internal_router.post(
    "/analyses/{analysis_id}/result",
    response_model=AnalysisOut,
    dependencies=[Depends(verify_internal_token)],
)
def receive_provider_result(analysis_id: str, body: ProviderResultIn, db: Session = Depends(get_db)):
    analysis = db.scalar(
        select(Analysis).options(selectinload(Analysis.fgs), selectinload(Analysis.feedback)).where(Analysis.id == analysis_id)
    )
    if not analysis:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="analysis not found")
    return apply_provider_result(db, analysis, body)
