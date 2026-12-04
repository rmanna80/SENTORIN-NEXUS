"""Test fixtures. Every test session runs against an isolated temporary data directory
and database; real local engines (Tesseract, YOLOX/ONNX, ffmpeg) are used - nothing is mocked."""
from __future__ import annotations

import io
import os
import tempfile
from pathlib import Path

import pytest

_TMP = tempfile.mkdtemp(prefix="nexus-test-")
os.environ.update({
    "NEXUS_ENV": "test", "NEXUS_DATA_DIR": _TMP, "NEXUS_SECRET_KEY": "test-secret-key-0123456789abcdef0123456789abcdef",
    "NEXUS_RATE_LIMIT_PER_MINUTE": "100000", "NEXUS_LOGIN_RATE_LIMIT_PER_MINUTE": "100000", "NEXUS_LLM_PROVIDER": "none",
    "NEXUS_DEFAULT_TIMEZONE": "UTC",
})
if os.environ.get("NEXUS_TEST_DATABASE_URL"):
    os.environ["NEXUS_DATABASE_URL"] = os.environ["NEXUS_TEST_DATABASE_URL"]

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from apps.api.main import app, bootstrap  # noqa: E402
from nexus_core import jobs  # noqa: E402
from nexus_core.db import Base, get_engine, session_scope  # noqa: E402
from nexus_core.models import Organization, Role, User  # noqa: E402
from security.authn import hash_password, limiter  # noqa: E402

PASSWORD = "Correct-Horse-Battery-9"


@pytest.fixture(scope="session", autouse=True)
def _schema():
    Base.metadata.drop_all(get_engine())
    bootstrap()
    yield


@pytest.fixture(autouse=True)
def _reset_limiter():
    limiter.reset()
    yield


@pytest.fixture(scope="session")
def client(_schema):
    with TestClient(app) as c:
        yield c


def make_user(email: str, role: str, org: str = "Test Org") -> str:
    with session_scope() as db:
        o = db.execute(select(Organization).where(Organization.name == org)).scalar_one_or_none()
        if o is None:
            o = Organization(name=org)
            db.add(o)
            db.flush()
        u = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if u is None:
            r = db.execute(select(Role).where(Role.name == role)).scalar_one()
            u = User(org_id=o.id, email=email, full_name=email.split("@")[0].title(), password_hash=hash_password(PASSWORD), role_id=r.id)
            db.add(u)
            db.flush()
        return u.id


def login(client, email: str) -> dict:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="session")
def users(client):
    ids = {name: make_user(f"{name}@test.local", role) for name, role in
           (("admin", "admin"), ("alice", "investigator"), ("bob", "investigator"), ("sam", "supervisor"), ("vera", "viewer"),
            ("audra", "auditor"), ("ana", "analyst"))}
    ids["mallory"] = make_user("mallory@other.local", "investigator", org="Other Org")
    return ids


@pytest.fixture(scope="session")
def alice(client, users):
    return login(client, "alice@test.local")


@pytest.fixture(scope="session")
def bob(client, users):
    return login(client, "bob@test.local")


def new_case(client, headers, number: str, title: str = "Test case", **kw) -> dict:
    r = client.post("/api/v1/cases", json={"case_number": number, "title": title, **kw}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def upload(client, headers, case_id: str, files: list[tuple[str, bytes]], **form) -> list[dict]:
    r = client.post("/api/v1/evidence/upload", data={"case_id": case_id, **form},
                    files=[("files", (name, io.BytesIO(data), "application/octet-stream")) for name, data in files], headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["items"]


def drain() -> int:
    return jobs.drain()


def run_analysis(client, headers, case_id: str) -> dict:
    r = client.post("/api/v1/analysis/comprehensive", json={"case_id": case_id}, headers=headers)
    assert r.status_code == 202, r.text
    drain()
    r = client.get("/api/v1/analysis/comprehensive", params={"case_id": case_id}, headers=headers)
    assert r.json()["status"] == "succeeded", r.json()
    return r.json()


FIXTURES = Path(__file__).parent / "fixtures"
