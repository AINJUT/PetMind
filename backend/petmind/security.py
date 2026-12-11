import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import timedelta
from typing import Optional, Tuple

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session as DBSession

from .config import get_settings
from .database import get_db
from .models import Session, User, UserKind, utcnow


bearer = HTTPBearer(auto_error=False)
PASSWORD_ITERATIONS = 310_000
LAST_USED_TOUCH_INTERVAL = timedelta(minutes=5)


@dataclass
class AuthContext:
    user: User
    session: Session


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS)
    return "pbkdf2_sha256${}${}${}".format(
        PASSWORD_ITERATIONS,
        base64.urlsafe_b64encode(salt).decode("ascii"),
        base64.urlsafe_b64encode(derived).decode("ascii"),
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt_text, expected_text = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        salt = base64.urlsafe_b64decode(salt_text.encode("ascii"))
        expected = base64.urlsafe_b64decode(expected_text.encode("ascii"))
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iterations))
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def normalize_email(email: str) -> str:
    return email.strip().lower()


def issue_session(db: DBSession, user: User, user_agent: Optional[str] = None) -> Tuple[Session, str, str]:
    settings = get_settings()
    access_token = secrets.token_urlsafe(32)
    refresh_token = secrets.token_urlsafe(48)
    now = utcnow()
    auth_session = Session(
        user_id=user.id,
        token_hash=hash_token(access_token),
        refresh_token_hash=hash_token(refresh_token),
        expires_at=now + timedelta(minutes=settings.access_token_ttl_minutes),
        refresh_expires_at=now + timedelta(days=settings.refresh_token_ttl_days),
        user_agent=(user_agent or "")[:300] or None,
        last_used_at=now,
    )
    db.add(auth_session)
    db.commit()
    db.refresh(auth_session)
    return auth_session, access_token, refresh_token


def create_guest_session(db: DBSession, user_agent: Optional[str] = None):
    user = User(kind=UserKind.guest)
    db.add(user)
    db.flush()
    auth_session, access_token, refresh_token = issue_session(db, user, user_agent)
    return user, auth_session, access_token, refresh_token


def rotate_session(db: DBSession, refresh_token: str, user_agent: Optional[str] = None):
    auth_session = db.scalar(select(Session).where(Session.refresh_token_hash == hash_token(refresh_token)))
    now = utcnow()
    if not auth_session or auth_session.revoked_at or as_aware(auth_session.refresh_expires_at) <= now:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid or expired refresh token")
    user = db.get(User, auth_session.user_id)
    if not user or user.deleted_at:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="account is unavailable")
    auth_session.revoked_at = now
    db.flush()
    new_session, access_token, new_refresh_token = issue_session(db, user, user_agent or auth_session.user_agent)
    return user, new_session, access_token, new_refresh_token


def current_auth(
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
    db: DBSession = Depends(get_db),
) -> AuthContext:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing bearer token")
    auth_session = db.scalar(select(Session).where(Session.token_hash == hash_token(credentials.credentials)))
    now = utcnow()
    if not auth_session or auth_session.revoked_at or as_aware(auth_session.expires_at) <= now:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid or expired session")
    user = db.get(User, auth_session.user_id)
    if not user or user.deleted_at:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="account is unavailable")
    if not auth_session.last_used_at or (now - as_aware(auth_session.last_used_at)) >= LAST_USED_TOUCH_INTERVAL:
        auth_session.last_used_at = now
        db.commit()
    return AuthContext(user=user, session=auth_session)


def current_user(auth: AuthContext = Depends(current_auth)) -> User:
    return auth.user


def as_aware(value):
    return value if value.tzinfo else value.replace(tzinfo=utcnow().tzinfo)

