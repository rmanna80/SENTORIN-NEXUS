"""Web sessions in an HttpOnly cookie with CSRF protection; TOTP secrets sealed and codes single-use
(ported from Panopticon's session design)."""
import time
import types
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from apps.api.main import app
from nexus_core.config import get_settings, reset_settings
from nexus_core.db import session_scope
from nexus_core.models import User
from security import authn
from security.encryption import generate_key_b64
from tests.conftest import PASSWORD, login, make_user

API = "/api/v1"
WEB = {"X-Nexus-Client": "web"}


@pytest.fixture
def browser(client):
    """A separate client, so the session cookie does not leak into the shared test client."""
    with TestClient(app) as c:
        yield c


def _web_login(c: TestClient, email: str) -> dict:
    r = c.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD}, headers=WEB)
    assert r.status_code == 200, r.text
    return r


def test_the_web_app_gets_a_cookie_not_a_token(browser, users):
    r = _web_login(browser, "alice@test.local")
    body = r.json()
    assert "access_token" not in body and len(body["csrf_token"]) == 64
    cookie = r.headers["set-cookie"].lower()
    assert "nexus_session=" in cookie and "httponly" in cookie and "samesite=strict" in cookie and "path=/api" in cookie
    me = browser.get(f"{API}/auth/me", headers=WEB)
    assert me.status_code == 200 and me.json()["email"] == "alice@test.local"
    assert me.json()["csrf_token"] == body["csrf_token"]  # the page can recover it after a reload


def test_changes_through_the_cookie_need_the_csrf_token(browser, users):
    csrf = _web_login(browser, "alice@test.local").json()["csrf_token"]
    case = {"case_number": f"CSRF-{time.time_ns()}", "title": "CSRF case"}
    assert browser.post(f"{API}/cases", json=case, headers=WEB).status_code == 403
    assert browser.post(f"{API}/cases", json=case, headers={**WEB, "X-CSRF-Token": "0" * 64}).status_code == 403
    assert browser.post(f"{API}/cases", json=case, headers={**WEB, "X-CSRF-Token": csrf}).status_code in (200, 201)
    # a bearer token (API clients, scripts) is not sent automatically by a browser, so it needs no CSRF token
    other = {"case_number": f"CSRF-B-{time.time_ns()}", "title": "Bearer case"}
    assert browser.post(f"{API}/cases", json=other, headers=login(browser, "alice@test.local")).status_code in (200, 201)


def test_sign_out_clears_the_cookie_and_ends_the_session(browser, users):
    csrf = _web_login(browser, "bob@test.local").json()["csrf_token"]
    stolen = _session_cookie(browser).value
    r = browser.post(f"{API}/auth/logout", headers={**WEB, "X-CSRF-Token": csrf})
    assert r.status_code == 200 and "nexus_session=" in r.headers["set-cookie"] and "max-age=0" in r.headers["set-cookie"].lower()
    assert browser.get(f"{API}/auth/me", headers=WEB).status_code == 401
    with TestClient(app) as attacker:  # a copy taken before sign-out no longer works either
        attacker.cookies.set("nexus_session", stolen, path="/api")
        assert attacker.get(f"{API}/auth/me").status_code == 401


def _session_cookie(c: TestClient):
    return [ck for ck in c.cookies.jar if ck.name == "nexus_session"][-1]


def test_a_cookie_session_slides_forward_and_keeps_its_csrf_token(browser, users):
    csrf = _web_login(browser, "alice@test.local").json()["csrf_token"]
    original = _session_cookie(browser)
    claims = authn.decode_token(original.value)
    near_expiry = {**claims, "exp": datetime.now(UTC) + timedelta(seconds=20), "iat": datetime.now(UTC)}
    browser.cookies.clear()
    browser.cookies.set("nexus_session", jwt.encode(near_expiry, get_settings().jwt_secret, algorithm="HS256"),
                        domain=original.domain, path=original.path)
    r = browser.get(f"{API}/auth/me", headers=WEB)
    assert r.status_code == 200 and "nexus_session=" in r.headers.get("set-cookie", "")
    renewed = authn.decode_token(_session_cookie(browser).value)
    assert renewed["sid"] == claims["sid"] and renewed["exp"] > near_expiry["exp"].timestamp()
    assert r.json()["csrf_token"] == csrf


def _hold_totp_clock(monkeypatch) -> dict:
    """Hold the TOTP clock in the middle of a 30-second step, so a step boundary cannot fall inside the test."""
    clock = {"now": (time.time() // 30) * 30 + 15}
    monkeypatch.setattr(authn, "time", types.SimpleNamespace(time=lambda: clock["now"], monotonic=time.monotonic))
    return clock


def test_totp_secrets_are_sealed_and_codes_work_once(client, users, monkeypatch):
    clock = _hold_totp_clock(monkeypatch)
    monkeypatch.setenv("NEXUS_VAULT_KEY", generate_key_b64())
    reset_settings()
    try:
        make_user("sealed@test.local", "viewer")
        h = login(client, "sealed@test.local")
        setup = client.post(f"{API}/auth/mfa/setup", headers=h).json()
        with session_scope() as db:
            stored = db.execute(select(User.totp_secret).where(User.email == "sealed@test.local")).scalar_one()
        assert stored.startswith("enc1:") and setup["secret"] not in stored
        code = authn.totp_code(setup["secret"])
        assert client.post(f"{API}/auth/mfa/enable", json={"code": code}, headers=h).status_code == 200
        r = client.post(f"{API}/auth/login", json={"email": "sealed@test.local", "password": PASSWORD}).json()
        assert client.post(f"{API}/auth/mfa", json={"mfa_token": r["mfa_token"], "code": code}).status_code == 401  # replay
        clock["now"] += 30
        nxt = authn.totp_code(setup["secret"])
        assert client.post(f"{API}/auth/mfa", json={"mfa_token": r["mfa_token"], "code": nxt}).status_code == 200
        r2 = client.post(f"{API}/auth/login", json={"email": "sealed@test.local", "password": PASSWORD}).json()
        assert client.post(f"{API}/auth/mfa", json={"mfa_token": r2["mfa_token"], "code": nxt}).status_code == 401  # replay
    finally:
        monkeypatch.delenv("NEXUS_VAULT_KEY")
        reset_settings()


def test_totp_steps_are_monotonic(monkeypatch):
    clock = _hold_totp_clock(monkeypatch)
    secret = authn.new_totp_secret()
    now_step = int(clock["now"] // 30)
    code = authn.totp_code(secret)
    assert authn.totp_step(secret, code) == now_step
    assert authn.totp_step(secret, code, after=now_step) is None
    assert authn.totp_step(secret, "000000" if code != "000000" else "111111") is None
