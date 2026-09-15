import hashlib
import secrets
from datetime import timedelta

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session as DBSession

from .config import get_settings
from .database import get_db
from .models import Session, User, utcnow


bearer = HTTPBearer(auto_error=False)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_guest_session(db: DBSession):
    settings = get_settings()
    raw_token = secrets.token_urlsafe(32)
    user = User()
    db.add(user)
    db.flush()
    session = Session(
        user_id=user.id,
        token_hash=hash_token(raw_token),
        expires_at=utcnow() + timedelta(days=settings.session_ttl_days),
    )
    db.add(session)
    db.commit()
    return user, session, raw_token


def current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
    db: DBSession = Depends(get_db),
) -> User:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing bearer token")
    session = db.scalar(select(Session).where(Session.token_hash == hash_token(credentials.credentials)))
    now = utcnow()
    if not session or session.revoked_at or session.expires_at.replace(tzinfo=timezone_or_utc(session.expires_at)) <= now:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid or expired session")
    user = db.get(User, session.user_id)
    if not user or user.deleted_at:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="account is unavailable")
    return user


def timezone_or_utc(value):
    return value.tzinfo or utcnow().tzinfo

