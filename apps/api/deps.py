from __future__ import annotations

import hmac
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nexus_core.config import get_settings
from nexus_core.db import get_db
from nexus_core.models import User
from security.authn import csrf_token, decode_token, issue_token

SESSION_COOKIE = "nexus_session"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def wants_cookie(request: Request) -> bool:
    """The web app identifies itself; it gets an HttpOnly cookie instead of a token it could be made to leak."""
    return request.headers.get("x-nexus-client", "").lower() == "web"


def set_session_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="strict", secure=s.env == "production",
                        path="/api", max_age=s.session_hours * 3600)


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/api", httponly=True, samesite="strict", secure=get_settings().env == "production")


def client_ip(request: Request) -> str:
    return request.client.host if request.client else ""


def current_user(request: Request, response: Response, db: Session = Depends(get_db)) -> User:
    """The signed-in user, from a bearer token (API clients, scripts) or the session cookie (the web app).

    Cookie-authenticated requests that change something must carry X-CSRF-Token, because the browser attaches
    the cookie by itself. A cookie session past half its life is renewed (up to NEXUS_SESSION_HOURS after sign-in)."""
    auth = request.headers.get("authorization", "")
    via_cookie = False
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
    elif cookie := request.cookies.get(SESSION_COOKIE):
        token, via_cookie = cookie, True
    else:
        raise HTTPException(401, "authentication required")
    claims = decode_token(token)
    if not claims or claims.get("typ") != "access":
        raise HTTPException(401, "invalid or expired session")
    user = db.get(User, claims["sub"])
    if user is None or not user.is_active or user.token_version != claims.get("tv"):
        raise HTTPException(401, "session revoked")
    request.state.user_id = user.id
    request.state.claims = claims
    if via_cookie:
        if request.method not in SAFE_METHODS and not hmac.compare_digest(request.headers.get("x-csrf-token", ""), csrf_token(claims)):
            raise HTTPException(403, "missing or invalid CSRF token")
        _renew(response, user, claims)
    return user


def _renew(response: Response, user: User, claims: dict) -> None:
    s = get_settings()
    now = datetime.now(UTC)
    exp = datetime.fromtimestamp(claims["exp"], UTC)
    signed_in = user.last_login_at.replace(tzinfo=UTC) if user.last_login_at and not user.last_login_at.tzinfo else user.last_login_at
    if exp - now > timedelta(minutes=s.access_token_minutes) / 2:
        return
    if signed_in is None or now - signed_in > timedelta(hours=s.session_hours):
        return  # the hard cap: sign in again
    token, _ = issue_token(user.id, user.token_version, sid=claims.get("sid"))
    set_session_cookie(response, token)


def ser(obj: Any, *fields: str, **extra: Any) -> dict:
    out = {}
    for f in fields:
        v = getattr(obj, f)
        out[f] = v.isoformat() if isinstance(v, datetime) else v
    out.update(extra)
    return out


def page(db: Session, query, limit: int, offset: int, fn) -> dict:
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    total = db.execute(select(func.count()).select_from(query.order_by(None).subquery())).scalar_one()
    rows = db.execute(query.limit(limit).offset(offset)).scalars().all()
    return {"items": [fn(r) for r in rows], "total": total, "limit": limit, "offset": offset}
