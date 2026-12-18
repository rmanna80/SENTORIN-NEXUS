"""SENTORIN NEXUS API (modular monolith). Run: uvicorn apps.api.main:app"""
from __future__ import annotations

import logging
import os
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, select

import agents.coordinator  # noqa: F401  (registers job handlers)
import agents.orchestrator  # noqa: F401
from apps.api.routers import admin, analysis, auth, cases, evidence, intel, reports, workflow
from nexus_core.config import get_settings
from nexus_core.db import session_scope
from nexus_core.models import Organization, Role, User
from nexus_core.schema import prepare_schema
from security.audit import audit, security_event
from security.authn import hash_password, limiter, validate_password_policy
from security.authorization import seed_roles

log = logging.getLogger("nexus.api")
VERSION = "0.1.0"


def bootstrap() -> None:
    """Bring the schema up to date (development) or check it (production; deployments run Alembic), seed roles, and
    create the first administrator from environment variables if no user exists."""
    s = get_settings()
    problems = s.production_problems()
    if problems:
        raise RuntimeError("refusing to start in production: " + "; ".join(problems))
    prepare_schema(s)     # development: brings the database up to date; production: refuses if it is behind
    with session_scope() as db:
        seed_roles(db)
        if db.execute(select(func.count(User.id))).scalar_one() == 0:
            email, pw = os.environ.get("NEXUS_BOOTSTRAP_ADMIN_EMAIL"), os.environ.get("NEXUS_BOOTSTRAP_ADMIN_PASSWORD")
            if email and pw:
                problem = validate_password_policy(pw)
                if problem:
                    raise RuntimeError(f"bootstrap admin password rejected: {problem}")
                org = Organization(name=os.environ.get("NEXUS_BOOTSTRAP_ORG", "Default Organization"))
                db.add(org)
                db.flush()
                role = db.execute(select(Role).where(Role.name == "admin")).scalar_one()
                u = User(org_id=org.id, email=email.lower(), full_name="System Administrator", password_hash=hash_password(pw), role_id=role.id)
                db.add(u)
                db.flush()
                audit(db, actor="system", action="user.bootstrap_admin", org_id=org.id, target_type="user", target_id=u.id)


@asynccontextmanager
async def lifespan(app: FastAPI):
    bootstrap()
    # Printed with uvicorn's own start-up lines: a web page whose address is not listed here cannot use the API, and
    # the browser reports that only as a failed request.
    origins = ", ".join(o.strip() for o in get_settings().cors_origins.split(",") if o.strip()) or "none"
    logging.getLogger("uvicorn.error").info("NEXUS accepts browser requests from: %s (NEXUS_CORS_ORIGINS)", origins)
    yield


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="SENTORIN NEXUS API", version=VERSION, lifespan=lifespan,
                  description="Investigative intelligence and evidence analysis platform. All endpoints except /auth/login, "
                              "/auth/mfa and /system/health require a bearer token, or (the web app) the HttpOnly session cookie plus an X-CSRF-Token header on changes. Case data additionally requires case membership.",
                  docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")
    # Registered before CORS so that it runs inside it. An exception that reaches Starlette's outermost error handler
    # is answered without CORS headers; the browser then reports a network failure and the web app can only say
    # "cannot reach the API", even though the API is running and its log says exactly what went wrong.
    @app.middleware("http")
    async def errors_inside_cors(request: Request, call_next):
        try:
            return await call_next(request)
        except Exception:
            log.exception("unhandled error on %s", request.url.path)
            return JSONResponse({"error": {"code": "internal_error", "message": "internal error (the API's log has the details)"}},
                                status_code=500)

    app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in s.cors_origins.split(",") if o.strip()],
                       allow_credentials=True, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-CSRF-Token", "X-Nexus-Client"],
                       expose_headers=["Content-Disposition", "X-Evidence-SHA256"])

    @app.middleware("http")
    async def hardening(request: Request, call_next):
        ip = request.client.host if request.client else "?"
        if not limiter.allow(f"ip:{ip}", s.rate_limit_per_minute):
            with session_scope() as db:
                security_event(db, "rate_limited", severity="warning", ip=ip, detail={"path": request.url.path})
            return JSONResponse({"error": {"code": "rate_limited", "message": "too many requests"}}, status_code=429,
                                headers={"Retry-After": "60"})
        t0 = time.perf_counter()
        resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'" \
            if not request.url.path.startswith("/api/docs") else "default-src 'self' 'unsafe-inline' cdn.jsdelivr.net fastapi.tiangolo.com; img-src 'self' data: fastapi.tiangolo.com"
        resp.headers["Server-Timing"] = f"app;dur={(time.perf_counter() - t0) * 1000:.1f}"
        return resp

    @app.exception_handler(HTTPException)
    async def http_err(request: Request, exc: HTTPException):
        if exc.status_code in (401, 403):
            try:
                with session_scope() as db:
                    security_event(db, "access_denied" if exc.status_code == 403 else "unauthenticated",
                                   severity="warning" if exc.status_code == 403 else "info",
                                   actor=getattr(request.state, "user_id", ""), ip=request.client.host if request.client else "",
                                   detail={"path": request.url.path, "method": request.method, "reason": str(exc.detail)})
            except Exception:  # pragma: no cover
                log.exception("failed to record security event")
        if exc.status_code >= 400 and exc.status_code not in (401, 403, 404):
            log.warning("%s %s -> %s: %s", request.method, request.url.path, exc.status_code, exc.detail)   # so the terminal says why
        return JSONResponse({"error": {"code": f"http_{exc.status_code}", "message": exc.detail}}, status_code=exc.status_code,
                            headers=getattr(exc, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def val_err(request: Request, exc: RequestValidationError):
        return JSONResponse({"error": {"code": "validation_error", "message": "request validation failed",
                                       "details": [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]}}, status_code=422)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):  # pragma: no cover
        log.exception("unhandled error on %s", request.url.path)
        return JSONResponse({"error": {"code": "internal_error", "message": "internal error"}}, status_code=500)

    for r in (auth.router, cases.router, evidence.router, analysis.router, intel.router, reports.router, workflow.router, admin.router):
        app.include_router(r, prefix="/api/v1")
    return app


app = create_app()
