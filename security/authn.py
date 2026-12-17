"""Authentication primitives: Argon2id password hashing, signed session tokens,
RFC 6238 TOTP, account lockout, and a small in-process rate limiter."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import struct
import threading
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from nexus_core.config import get_settings

_ph = PasswordHasher()  # Argon2id, library defaults (RFC 9106 low-memory profile)
_DUMMY = _ph.hash("nexus-dummy-password-for-constant-time")


def validate_password_policy(password: str) -> str | None:
    if len(password) < 12:
        return "password must be at least 12 characters"
    classes = sum(bool(f(password)) for f in (
        lambda p: any(c.islower() for c in p), lambda p: any(c.isupper() for c in p),
        lambda p: any(c.isdigit() for c in p), lambda p: any(not c.isalnum() for c in p)))
    if classes < 3:
        return "password must mix at least three of: lowercase, uppercase, digits, symbols"
    return None


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(stored: str | None, password: str) -> bool:
    try:
        return _ph.verify(stored or _DUMMY, password) and stored is not None
    except (VerificationError, InvalidHashError):
        return False


# ----------------------------------------------------------------------------- tokens

def issue_token(user_id: str, token_version: int, *, mfa_pending: bool = False, sid: str | None = None) -> tuple[str, datetime]:
    """A signed session token. ``sid`` names the sign-in it belongs to and survives renewal, so the CSRF token
    derived from it stays valid while the browser's session slides forward."""
    s = get_settings()
    exp = datetime.now(UTC) + (timedelta(minutes=5) if mfa_pending else timedelta(minutes=s.access_token_minutes))
    payload = {"sub": user_id, "tv": token_version, "exp": exp, "iat": datetime.now(UTC),
               "typ": "mfa" if mfa_pending else "access", "jti": os.urandom(8).hex(), "sid": sid or os.urandom(12).hex()}
    return jwt.encode(payload, s.jwt_secret, algorithm="HS256"), exp


def csrf_token(claims: dict) -> str:
    """Required in X-CSRF-Token on every state-changing request that authenticates with the session cookie."""
    return hmac.new(get_settings().jwt_secret.encode(), b"nexus-csrf|" + str(claims.get("sid", "")).encode(), hashlib.sha256).hexdigest()


def decode_token(token: str) -> dict | None:
    try:
        return jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"],
                          options={"require": ["exp", "sub", "typ"]})
    except jwt.PyJWTError:
        return None


# ----------------------------------------------------------------------------- TOTP (RFC 6238)

def new_totp_secret() -> str:
    return base64.b32encode(os.urandom(20)).decode()


def totp_code(secret: str, at: float | None = None, step: int = 30, digits: int = 6) -> str:
    counter = int((at if at is not None else time.time()) // step)
    mac = hmac.new(base64.b32decode(secret), struct.pack(">Q", counter), hashlib.sha1).digest()
    off = mac[-1] & 0x0F
    code = (struct.unpack(">I", mac[off:off + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code).zfill(digits)


def verify_totp(secret: str, code: str, window: int = 1) -> bool:
    return totp_step(secret, code, window) is not None


def totp_step(secret: str, code: str, window: int = 1, *, after: int = 0) -> int | None:
    """The 30-second time step that ``code`` belongs to, if it is valid and later than ``after``.

    Callers store the step they accepted and pass it as ``after`` next time, so each code works once
    (RFC 6238 section 5.2): a code read over someone's shoulder or replayed from a log is refused."""
    now = time.time()
    code = code.strip()
    for d in range(-window, window + 1):
        step = int((now + d * 30) // 30)
        if step > after and hmac.compare_digest(totp_code(secret, step * 30), code):
            return step
    return None


# ----------------------------------------------------------------------------- TOTP secrets at rest

def seal_totp_secret(secret: str, user_id: str) -> str:
    """Encrypt a TOTP seed under the vault key (bound to its user). Without a vault key (development only;
    production refuses to start without one) the seed is stored as it is."""
    from security.envelope import load_ring

    s = get_settings()
    ring = load_ring(s.vault_key_b64, s.vault_previous_keys)
    if ring is None:
        return secret
    nonce = os.urandom(12)
    ct = AESGCM(ring.current).encrypt(nonce, secret.encode(), b"nexus-totp|" + user_id.encode())
    return "enc1:" + ring.current_id + ":" + base64.b64encode(nonce + ct).decode()


def open_totp_secret(stored: str, user_id: str) -> str:
    if not stored.startswith("enc1:"):
        return stored  # stored before encryption was available
    from security.envelope import load_ring

    _, kid, blob = stored.split(":", 2)
    s = get_settings()
    ring = load_ring(s.vault_key_b64, s.vault_previous_keys)
    key = ring.find(kid) if ring else None
    if key is None:
        raise ValueError("the TOTP secret is encrypted under a vault key that is not configured")
    raw = base64.b64decode(blob)
    return AESGCM(key).decrypt(raw[:12], raw[12:], b"nexus-totp|" + user_id.encode()).decode()


def totp_uri(secret: str, email: str) -> str:
    return f"otpauth://totp/SENTORIN%20NEXUS:{email}?secret={secret}&issuer=SENTORIN%20NEXUS"


# ----------------------------------------------------------------------------- rate limiting

class RateLimiter:
    """Sliding-window limiter. In-process only: adequate for a single API process;
    a multi-process deployment must front the API with a shared limiter (documented)."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, window_s: float = 60.0) -> bool:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > window_s:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()
