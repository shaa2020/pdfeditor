from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import (
    client_ip,
    create_session,
    get_current_user,
    revoke_user_sessions,
    hash_password,
    login_limiter,
    require_role,
    revoke_session,
    verify_password,
)
from app.core.tenancy import set_workspace
from app.models import User, Workspace
from app.schemas import LoginIn, RegisterIn, UserCreateIn, UserOut, UserUpdateIn
from app.services.audit import audit

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _set_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(
        s.session_cookie_name, token, httponly=True, secure=s.cookie_secure, samesite="lax",
        max_age=s.session_ttl_hours * 3600, path="/",
    )


@router.get("/status")
def auth_status(db: Session = Depends(get_db)):
    has_users = (db.scalar(select(func.count(User.id))) or 0) > 0
    return {"has_users": has_users, "registration_open": (not has_users) or get_settings().allow_registration}


@router.post("/register", response_model=UserOut)
def register(body: RegisterIn, request: Request, response: Response, db: Session = Depends(get_db)):
    login_limiter.check(f"register:{client_ip(request)}")
    count = db.scalar(select(func.count(User.id))) or 0
    if count > 0 and not get_settings().allow_registration:
        raise HTTPException(403, "Registration is closed. Ask an administrator to create an account for you.")
    if db.scalar(select(User).where(func.lower(User.email) == body.email.lower())):
        raise HTTPException(409, "An account with this email already exists.")
    workspace_name = f"{body.full_name.strip() or body.email.split('@')[0]}'s workspace"[:200]
    workspace = Workspace(name=workspace_name)
    db.add(workspace)
    db.flush()
    user = User(email=body.email.lower(), full_name=body.full_name, password_hash=hash_password(body.password),
                role="admin", workspace_id=workspace.id)
    db.add(user)
    db.flush()
    workspace.created_by_id = user.id
    set_workspace(db, workspace.id)
    audit(db, user, "user.registered", "user", user.id, summary=f"{user.email} registered", request=request)
    db.commit()
    _set_cookie(response, create_session(db, user, request))
    return user


@router.post("/login", response_model=UserOut)
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    login_limiter.check(f"login:{client_ip(request)}")
    user = db.scalar(select(User).where(func.lower(User.email) == body.email.lower()))
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password.")
    if not user.is_active:
        raise HTTPException(403, "This account has been disabled.")
    if not user.workspace_id:
        raise HTTPException(403, "This account has no workspace. Contact an administrator.")
    set_workspace(db, user.workspace_id)
    token = create_session(db, user, request)
    audit(db, user, "user.login", "user", user.id, summary=f"{user.email} signed in", request=request, commit=True)
    _set_cookie(response, token)
    return user


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    s = get_settings()
    token = request.cookies.get(s.session_cookie_name)
    if token:
        revoke_session(db, token)
    response.delete_cookie(s.session_cookie_name, path="/")
    return {"ok": True}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


# ---- user administration (admins only)

@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), _: User = Depends(require_role("admin"))):
    return db.scalars(select(User).order_by(User.created_at)).all()


@router.post("/users", response_model=UserOut)
def create_user(body: UserCreateIn, request: Request, db: Session = Depends(get_db),
                admin: User = Depends(require_role("admin"))):
    if db.scalar(select(User).where(func.lower(User.email) == body.email.lower())
                 .execution_options(ignore_workspace_scope=True)):
        raise HTTPException(409, "An account with this email already exists.")
    user = User(email=body.email.lower(), full_name=body.full_name, password_hash=hash_password(body.password),
                role=body.role, workspace_id=admin.workspace_id)
    db.add(user)
    db.flush()
    audit(db, admin, "user.created", "user", user.id, summary=f"Created user {user.email} ({user.role})",
          request=request)
    db.commit()
    return user


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: str, body: UserUpdateIn, request: Request, db: Session = Depends(get_db),
                admin: User = Depends(require_role("admin"))):
    import uuid as _uuid

    user = db.get(User, _uuid.UUID(user_id))
    if not user:
        raise HTTPException(404, "User not found.")
    if user.id == admin.id and (body.role not in (None, "admin") or body.is_active is False):
        raise HTTPException(400, "You cannot remove your own administrator access.")
    for field in ("full_name", "role", "is_active"):
        val = getattr(body, field)
        if val is not None:
            setattr(user, field, val)
    if body.password:
        user.password_hash = hash_password(body.password)
    if body.password or body.is_active is False:
        # Force a fresh login with the new password / lock the account out immediately.
        revoke_user_sessions(db, user)
    audit(db, admin, "user.updated", "user", user.id, summary=f"Updated user {user.email}", request=request)
    db.commit()
    return user

