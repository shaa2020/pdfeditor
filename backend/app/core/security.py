"""Authentication, sessions and role checks."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import bcrypt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.tenancy import set_workspace
from app.models import User, UserSession

ROLE_LEVEL = {"viewer": 0, "editor": 1, "admin": 2}


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8")[:72], bcrypt.gensalt(rounds=12)).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8")[:72], hashed.encode())
    except ValueError:
        return False


def _token_hash(token: str) -> str:
    # Keyed hash: a leaked sessions table cannot be used without the secret key.
    return hmac.new(get_settings().secret_key.encode(), token.encode(), hashlib.sha256).hexdigest()


def revoke_user_sessions(db: Session, user: User) -> None:
    db.query(UserSession).filter(UserSession.user_id == user.id).delete(synchronize_session=False)


def create_session(db: Session, user: User, request: Request) -> str:
    settings = get_settings()
    token = secrets.token_urlsafe(48)
    db.add(
        UserSession(
            user_id=user.id,
            token_hash=_token_hash(token),
            expires_at=datetime.now(timezone.utc) + timedelta(hours=settings.session_ttl_hours),
            ip_address=client_ip(request),
            user_agent=(request.headers.get("user-agent") or "")[:500],
        )
    )
    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    return token


def revoke_session(db: Session, token: str) -> None:
    sess = db.scalar(select(UserSession).where(UserSession.token_hash == _token_hash(token)))
    if sess and not sess.revoked_at:
        sess.revoked_at = datetime.now(timezone.utc)
        db.commit()


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    settings = get_settings()
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            token = auth[7:]
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    sess = db.scalar(select(UserSession).where(UserSession.token_hash == _token_hash(token)))
    now = datetime.now(timezone.utc)
    if not sess or sess.revoked_at:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired. Please sign in again.")
    expires = sess.expires_at if sess.expires_at.tzinfo else sess.expires_at.replace(tzinfo=timezone.utc)
    if expires < now:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired. Please sign in again.")
    user = db.get(User, sess.user_id)
    if not user or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account disabled")
    if not user.workspace_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account has no workspace. Contact an administrator.")
    set_workspace(db, user.workspace_id)
    request.state.user = user
    return user


def require_role(role: str):
    def checker(user: User = Depends(get_current_user)) -> User:
        if ROLE_LEVEL.get(user.role, -1) < ROLE_LEVEL[role]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to perform this action.")
        return user

    return checker


class RateLimiter:
    """Simple in-memory sliding-window limiter (per process) for login attempts."""

    def __init__(self, limit: int, window_seconds: int):
        self.limit = limit
        self.window = window_seconds
        self.hits: dict[str, deque[float]] = defaultdict(deque)
        self.lock = threading.Lock()

    def check(self, key: str) -> None:
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                                    "Too many attempts. Please wait a minute and try again.")
            q.append(now)


login_limiter = RateLimiter(limit=10, window_seconds=60)
# Reset emails per address: stops someone flooding a mailbox.
reset_email_limiter = RateLimiter(limit=3, window_seconds=900)

