from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.deps import clear_session_cookie, client_ip, current_user, ser, set_session_cookie, wants_cookie
from nexus_core.config import get_settings
from nexus_core.db import get_db
from nexus_core.models import Department, Organization, Role, User
from security import authn
from security.audit import audit, security_event
from security.authorization import require, user_permissions

router = APIRouter(tags=["auth & users"])


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=1024)


class MfaIn(BaseModel):
    mfa_token: str
    code: str = Field(min_length=6, max_length=8)


class CodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=8)


class PasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(max_length=1024)


class UserIn(BaseModel):
    email: str = Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    full_name: str = Field(min_length=1, max_length=200)
    password: str = Field(max_length=1024)
    role: str
    department: str | None = None


class UserPatch(BaseModel):
    full_name: str | None = None
    role: str | None = None
    is_active: bool | None = None
    reset_mfa: bool = False
    unlock: bool = False


def _user_out(u: User) -> dict:
    return ser(u, "id", "email", "full_name", "is_active", "mfa_enabled", "created_at", "last_login_at", "org_id",
               role=u.role.name, permissions=sorted(user_permissions(u)),
               locked=bool(u.locked_until and _aware(u.locked_until) > datetime.now(UTC)))


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _session(u: User, request: Request, response: Response, sid: str | None = None) -> dict:
    """Start (or continue, with ``sid``) a session. The web app gets an HttpOnly cookie and a CSRF token and never
    sees the session token; other clients get the token to send as a bearer header."""
    token, exp = authn.issue_token(u.id, u.token_version, sid=sid)
    out = {"token_type": "bearer", "expires_at": exp.isoformat(), "user": _user_out(u)}
    if wants_cookie(request):
        set_session_cookie(response, token)
        out["csrf_token"] = authn.csrf_token(authn.decode_token(token) or {})
    else:
        out["access_token"] = token
    return out


@router.post("/auth/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    s, ip = get_settings(), client_ip(request)
    email = body.email.strip().lower()
    if not authn.limiter.allow(f"login:{ip}", s.login_rate_limit_per_minute) or not authn.limiter.allow(f"login:{email}", s.login_rate_limit_per_minute):
        security_event(db, "login_rate_limited", severity="warning", actor=email, ip=ip)
        db.commit()
        raise HTTPException(429, "too many login attempts; try again later")
    u = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    now = datetime.now(UTC)
    if u is not None and u.locked_until and _aware(u.locked_until) > now:
        authn.verify_password(None, body.password)  # keep timing uniform
        security_event(db, "login_locked", severity="warning", actor=email, ip=ip, org_id=u.org_id)
        db.commit()
        raise HTTPException(401, "invalid credentials or account locked")
    ok = authn.verify_password(u.password_hash if u else None, body.password)
    if not ok or u is None or not u.is_active:
        if u is not None:
            u.failed_attempts += 1
            if u.failed_attempts >= s.lockout_threshold:
                u.locked_until = now + timedelta(minutes=s.lockout_minutes)
                u.failed_attempts = 0
                security_event(db, "account_locked", severity="warning", actor=email, ip=ip, org_id=u.org_id)
                audit(db, actor="system", action="user.locked", org_id=u.org_id, target_type="user", target_id=u.id, ip=ip)
        security_event(db, "login_failed", severity="info", actor=email, ip=ip, org_id=u.org_id if u else None)
        db.commit()
        raise HTTPException(401, "invalid credentials or account locked")
    u.failed_attempts = 0
    u.locked_until = None
    if u.mfa_enabled:
        token, _ = authn.issue_token(u.id, u.token_version, mfa_pending=True)
        db.commit()
        return {"mfa_required": True, "mfa_token": token}
    u.last_login_at = now
    audit(db, actor=u.id, action="auth.login", org_id=u.org_id, ip=ip)
    db.commit()
    return _session(u, request, response)


@router.post("/auth/mfa")
def mfa(body: MfaIn, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = client_ip(request)
    claims = authn.decode_token(body.mfa_token)
    if not claims or claims.get("typ") != "mfa":
        raise HTTPException(401, "invalid or expired MFA session")
    u = db.get(User, claims["sub"])
    if u is None or not u.is_active or not u.totp_secret or u.token_version != claims.get("tv"):
        raise HTTPException(401, "invalid MFA session")
    step = authn.totp_step(authn.open_totp_secret(u.totp_secret, u.id), body.code, after=u.totp_last_step or 0) \
        if authn.limiter.allow(f"mfa:{u.id}", 8) else None
    if step is None:
        security_event(db, "mfa_failed", severity="warning", actor=u.email, ip=ip, org_id=u.org_id)
        db.commit()
        raise HTTPException(401, "invalid code")
    u.totp_last_step = step  # this code (and any earlier one) will not be accepted again
    u.last_login_at = datetime.now(UTC)
    audit(db, actor=u.id, action="auth.login", org_id=u.org_id, ip=ip, detail={"mfa": True})
    db.commit()
    return _session(u, request, response)


@router.post("/auth/refresh")
def refresh(request: Request, response: Response, user: User = Depends(current_user)):
    """Sliding session with a hard cap: a token can be renewed until NEXUS_SESSION_HOURS after sign-in."""
    last = _aware(user.last_login_at) if user.last_login_at else datetime.now(UTC)
    if datetime.now(UTC) - last > timedelta(hours=get_settings().session_hours):
        raise HTTPException(401, "session expired; sign in again")
    return _session(user, request, response, sid=request.state.claims.get("sid"))


@router.post("/auth/logout")
def logout(request: Request, response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    user.token_version += 1  # revokes every outstanding token for this user
    audit(db, actor=user.id, action="auth.logout", org_id=user.org_id, ip=client_ip(request))
    db.commit()
    clear_session_cookie(response)
    return {"ok": True}


@router.get("/auth/me")
def me(request: Request, user: User = Depends(current_user)):
    """The signed-in user; for the web app also the CSRF token, which it keeps only in memory and so must ask
    for again after a page reload."""
    out = _user_out(user)
    if request.cookies.get("nexus_session") and not request.headers.get("authorization"):
        out["csrf_token"] = authn.csrf_token(request.state.claims)
    return out


@router.post("/auth/password")
def change_password(body: PasswordIn, request: Request, response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not authn.verify_password(user.password_hash, body.current_password):
        raise HTTPException(400, "current password is incorrect")
    problem = authn.validate_password_policy(body.new_password)
    if problem:
        raise HTTPException(400, problem)
    user.password_hash = authn.hash_password(body.new_password)
    user.token_version += 1
    audit(db, actor=user.id, action="auth.password_changed", org_id=user.org_id, ip=client_ip(request))
    db.commit()
    return _session(user, request, response)


@router.post("/auth/mfa/setup")
def mfa_setup(user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.mfa_enabled:
        raise HTTPException(400, "MFA already enabled")
    secret = authn.new_totp_secret()
    user.totp_secret = authn.seal_totp_secret(secret, user.id)
    db.commit()
    return {"secret": secret, "otpauth_uri": authn.totp_uri(secret, user.email)}


@router.post("/auth/mfa/enable")
def mfa_enable(body: CodeIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    step = authn.totp_step(authn.open_totp_secret(user.totp_secret, user.id), body.code, after=user.totp_last_step or 0) \
        if user.totp_secret else None
    if step is None:
        raise HTTPException(400, "invalid code")
    user.totp_last_step = step
    user.mfa_enabled = True
    audit(db, actor=user.id, action="auth.mfa_enabled", org_id=user.org_id, ip=client_ip(request))
    db.commit()
    return {"mfa_enabled": True}


# ----------------------------------------------------------------------------- users / org

@router.get("/users")
def list_users(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Directory of users in the caller's organization (needed to assign case members).
    Full account details are returned only to user managers."""
    rows = db.execute(select(User).where(User.org_id == user.org_id).order_by(User.email)).scalars().all()
    if "user.manage" in user_permissions(user):
        return {"items": [_user_out(u) for u in rows], "total": len(rows)}
    return {"items": [{"id": u.id, "email": u.email, "full_name": u.full_name, "role": u.role.name, "is_active": u.is_active} for u in rows if u.is_active],
            "total": len(rows)}


@router.post("/users", status_code=201)
def create_user(body: UserIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require(user, "user.manage")
    problem = authn.validate_password_policy(body.password)
    if problem:
        raise HTTPException(400, problem)
    role = db.execute(select(Role).where(Role.name == body.role)).scalar_one_or_none()
    if role is None:
        raise HTTPException(400, "unknown role")
    if db.execute(select(User).where(User.email == body.email.lower())).scalar_one_or_none():
        raise HTTPException(409, "email already registered")
    dept_id = None
    if body.department:
        dept = db.execute(select(Department).where(Department.org_id == user.org_id, Department.name == body.department)).scalar_one_or_none()
        if dept is None:
            dept = Department(org_id=user.org_id, name=body.department)
            db.add(dept)
            db.flush()
        dept_id = dept.id
    u = User(org_id=user.org_id, email=body.email.lower(), full_name=body.full_name, password_hash=authn.hash_password(body.password),
             role_id=role.id, department_id=dept_id)
    db.add(u)
    db.flush()
    audit(db, actor=user.id, action="user.create", org_id=user.org_id, target_type="user", target_id=u.id,
          detail={"role": role.name}, ip=client_ip(request))
    db.commit()
    db.refresh(u)
    return _user_out(u)


@router.patch("/users/{user_id}")
def patch_user(user_id: str, body: UserPatch, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require(user, "user.manage")
    u = db.get(User, user_id)
    if u is None or u.org_id != user.org_id:
        raise HTTPException(404, "user not found")
    changes = {}
    if body.full_name is not None:
        u.full_name = body.full_name
        changes["full_name"] = True
    if body.role is not None:
        role = db.execute(select(Role).where(Role.name == body.role)).scalar_one_or_none()
        if role is None:
            raise HTTPException(400, "unknown role")
        if u.id == user.id and role.name != "admin":
            raise HTTPException(400, "administrators cannot remove their own admin role")
        u.role_id, changes["role"] = role.id, role.name
        u.token_version += 1
    if body.is_active is not None:
        if u.id == user.id and not body.is_active:
            raise HTTPException(400, "you cannot deactivate your own account")
        u.is_active, changes["is_active"] = body.is_active, body.is_active
        u.token_version += 1
    if body.reset_mfa:
        u.mfa_enabled, u.totp_secret, changes["reset_mfa"] = False, None, True
    if body.unlock:
        u.locked_until, u.failed_attempts, changes["unlock"] = None, 0, True
    audit(db, actor=user.id, action="user.update", org_id=user.org_id, target_type="user", target_id=u.id, detail=changes, ip=client_ip(request))
    db.commit()
    db.refresh(u)
    return _user_out(u)


@router.get("/organizations")
def organizations(user: User = Depends(current_user), db: Session = Depends(get_db)):
    org = db.get(Organization, user.org_id)
    depts = db.execute(select(Department).where(Department.org_id == user.org_id)).scalars().all()
    roles = db.execute(select(Role).order_by(Role.name)).scalars().all()
    return {"items": [{"id": org.id, "name": org.name, "departments": [{"id": d.id, "name": d.name} for d in depts]}],
            "roles": [{"name": r.name, "permissions": sorted(p.code for p in r.permissions)} for r in roles]}
