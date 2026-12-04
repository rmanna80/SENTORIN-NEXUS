from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nexus_core.db import get_db
from nexus_core.models import User
from security.authn import decode_token


def client_ip(request: Request) -> str:
    return request.client.host if request.client else ""


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise HTTPException(401, "authentication required")
    claims = decode_token(auth[7:].strip())
    if not claims or claims.get("typ") != "access":
        raise HTTPException(401, "invalid or expired session")
    user = db.get(User, claims["sub"])
    if user is None or not user.is_active or user.token_version != claims.get("tv"):
        raise HTTPException(401, "session revoked")
    request.state.user_id = user.id
    request.state.claims = claims
    return user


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
