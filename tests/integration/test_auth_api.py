import time
import types

from sqlalchemy import select

from nexus_core.db import session_scope
from nexus_core.models import SecurityEvent, User
from security import authn
from tests.conftest import PASSWORD, login, make_user

API = "/api/v1"


def test_login_me_and_bad_credentials(client, users):
    h = login(client, "alice@test.local")
    me = client.get(f"{API}/auth/me", headers=h).json()
    assert me["email"] == "alice@test.local" and me["role"] == "investigator" and "evidence.upload" in me["permissions"]
    assert client.post(f"{API}/auth/login", json={"email": "alice@test.local", "password": "nope"}).status_code == 401
    # unknown user: same response as a wrong password (no account enumeration)
    r1 = client.post(f"{API}/auth/login", json={"email": "ghost@test.local", "password": "nope"})
    r2 = client.post(f"{API}/auth/login", json={"email": "alice@test.local", "password": "nope"})
    assert r1.status_code == r2.status_code == 401 and r1.json() == r2.json()


def test_requires_token_and_rejects_garbage(client):
    assert client.get(f"{API}/cases").status_code == 401
    assert client.get(f"{API}/cases", headers={"Authorization": "Bearer garbage"}).status_code == 401
    assert client.get(f"{API}/system/health").status_code == 200


def test_logout_revokes_all_tokens(client, users):
    make_user("temp1@test.local", "viewer")
    h = login(client, "temp1@test.local")
    assert client.get(f"{API}/auth/me", headers=h).status_code == 200
    assert client.post(f"{API}/auth/logout", headers=h).status_code == 200
    assert client.get(f"{API}/auth/me", headers=h).status_code == 401


def test_account_lockout_and_admin_unlock(client, users):
    uid = make_user("lock@test.local", "viewer")
    for _ in range(5):
        assert client.post(f"{API}/auth/login", json={"email": "lock@test.local", "password": "wrong"}).status_code == 401
    # correct password is refused while locked
    assert client.post(f"{API}/auth/login", json={"email": "lock@test.local", "password": PASSWORD}).status_code == 401
    with session_scope() as db:
        assert db.execute(select(SecurityEvent).where(SecurityEvent.kind == "account_locked", SecurityEvent.actor == "lock@test.local")).scalars().first()
    admin = login(client, "admin@test.local")
    assert client.patch(f"{API}/users/{uid}", json={"unlock": True}, headers=admin).status_code == 200
    login(client, "lock@test.local")


def test_mfa_enrolment_and_login(client, users, monkeypatch):
    # the TOTP clock is held in the middle of one 30-second step: with a live clock the replay check below failed
    # whenever the step changed between enrolment and login (password hashing alone takes a noticeable part of a step)
    clock = {"now": (time.time() // 30) * 30 + 15}
    monkeypatch.setattr(authn, "time", types.SimpleNamespace(time=lambda: clock["now"], monotonic=time.monotonic))
    make_user("mfa@test.local", "viewer")
    h = login(client, "mfa@test.local")
    setup = client.post(f"{API}/auth/mfa/setup", headers=h).json()
    assert setup["otpauth_uri"].startswith("otpauth://totp/")
    wrong = next(c for c in ("000000", "111111") if c != authn.totp_code(setup["secret"]))
    assert client.post(f"{API}/auth/mfa/enable", json={"code": wrong}, headers=h).status_code == 400
    assert client.post(f"{API}/auth/mfa/enable", json={"code": authn.totp_code(setup["secret"])}, headers=h).status_code == 200
    r = client.post(f"{API}/auth/login", json={"email": "mfa@test.local", "password": PASSWORD}).json()
    assert r["mfa_required"] and "access_token" not in r
    # the MFA-pending token is not an access token
    assert client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {r['mfa_token']}"}).status_code == 401
    assert client.post(f"{API}/auth/mfa", json={"mfa_token": r["mfa_token"], "code": "123456"}).status_code == 401
    # the code used to enable MFA cannot be used again (each code once, RFC 6238 5.2) ...
    assert client.post(f"{API}/auth/mfa", json={"mfa_token": r["mfa_token"], "code": authn.totp_code(setup["secret"])}).status_code == 401
    # ... the next one can
    clock["now"] += 30
    ok = client.post(f"{API}/auth/mfa", json={"mfa_token": r["mfa_token"], "code": authn.totp_code(setup["secret"])})
    assert ok.status_code == 200 and ok.json()["user"]["mfa_enabled"]


def test_password_change_enforces_policy_and_rotates_sessions(client, users):
    make_user("pw@test.local", "viewer")
    h = login(client, "pw@test.local")
    assert client.post(f"{API}/auth/password", json={"current_password": PASSWORD, "new_password": "weak"}, headers=h).status_code == 400
    assert client.post(f"{API}/auth/password", json={"current_password": "wrong", "new_password": "Another-Strong-Pass-7"}, headers=h).status_code == 400
    r = client.post(f"{API}/auth/password", json={"current_password": PASSWORD, "new_password": "Another-Strong-Pass-7"}, headers=h)
    assert r.status_code == 200
    assert client.get(f"{API}/auth/me", headers=h).status_code == 401  # old token revoked
    assert client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).status_code == 200


def test_user_management_requires_permission(client, users, alice):
    body = {"email": "new@test.local", "full_name": "New User", "password": PASSWORD, "role": "viewer"}
    assert client.post(f"{API}/users", json=body, headers=alice).status_code == 403
    admin = login(client, "admin@test.local")
    r = client.post(f"{API}/users", json=body, headers=admin)
    assert r.status_code == 201 and r.json()["role"] == "viewer"
    assert client.post(f"{API}/users", json=body, headers=admin).status_code == 409
    assert client.post(f"{API}/users", json={**body, "email": "x@test.local", "password": "short"}, headers=admin).status_code == 400
    assert client.post(f"{API}/users", json={**body, "email": "not-an-email"}, headers=admin).status_code == 422
    # deactivation revokes access immediately
    h_new = login(client, "new@test.local")
    client.patch(f"{API}/users/{r.json()['id']}", json={"is_active": False}, headers=admin)
    assert client.get(f"{API}/auth/me", headers=h_new).status_code == 401
    with session_scope() as db:
        assert db.execute(select(User).where(User.email == "new@test.local")).scalar_one().password_hash.startswith("$argon2id$")


def test_login_rate_limit(client, users, monkeypatch):
    from nexus_core import config

    monkeypatch.setenv("NEXUS_LOGIN_RATE_LIMIT_PER_MINUTE", "3")
    config.reset_settings()
    try:
        codes = [client.post(f"{API}/auth/login", json={"email": "rl@test.local", "password": "x"}).status_code for _ in range(5)]
        assert codes[:3] == [401, 401, 401] and codes[3:] == [429, 429]
    finally:
        monkeypatch.undo()
        config.reset_settings()
