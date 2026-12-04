import base64
import time

import pytest
from cryptography.exceptions import InvalidTag

from security import authn
from security.encryption import decrypt_blob, encrypt_blob, generate_key_b64, load_vault_key
from security.uploads import safe_filename


def test_password_hash_roundtrip_and_policy():
    h = authn.hash_password("Correct-Horse-Battery-9")
    assert h.startswith("$argon2id$")
    assert authn.verify_password(h, "Correct-Horse-Battery-9")
    assert not authn.verify_password(h, "wrong")
    assert not authn.verify_password(None, "anything")
    assert authn.validate_password_policy("short") is not None
    assert authn.validate_password_policy("alllowercaseletters") is not None
    assert authn.validate_password_policy("Correct-Horse-Battery-9") is None


def test_totp_matches_rfc6238_vector():
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert authn.totp_code(secret, at=59, digits=8) == "94287082"
    assert authn.totp_code(secret, at=1111111109, digits=8) == "07081804"
    now_code = authn.totp_code(secret)
    assert authn.verify_totp(secret, now_code)
    assert not authn.verify_totp(secret, "000000") or now_code == "000000"


def test_token_roundtrip_tamper_and_type():
    tok, _ = authn.issue_token("u1", 3)
    claims = authn.decode_token(tok)
    assert claims["sub"] == "u1" and claims["tv"] == 3 and claims["typ"] == "access"
    assert authn.decode_token(tok[:-2] + "xx") is None
    assert authn.decode_token("not.a.token") is None
    mfa, _ = authn.issue_token("u1", 3, mfa_pending=True)
    assert authn.decode_token(mfa)["typ"] == "mfa"


def test_rate_limiter_window():
    rl = authn.RateLimiter()
    assert all(rl.allow("k", 3, 0.2) for _ in range(3))
    assert not rl.allow("k", 3, 0.2)
    time.sleep(0.25)
    assert rl.allow("k", 3, 0.2)


def test_aes_gcm_roundtrip_tamper_and_aad_binding():
    key = load_vault_key(generate_key_b64())
    blob = encrypt_blob(key, b"evidence bytes", aad=b"originals/ab/cd/x")
    assert b"evidence bytes" not in blob
    assert decrypt_blob(key, blob, aad=b"originals/ab/cd/x") == b"evidence bytes"
    with pytest.raises(InvalidTag):
        decrypt_blob(key, blob[:-1] + bytes([blob[-1] ^ 1]), aad=b"originals/ab/cd/x")
    with pytest.raises(InvalidTag):  # ciphertext moved to a different storage key
        decrypt_blob(key, blob, aad=b"originals/zz/zz/y")
    with pytest.raises(ValueError):
        load_vault_key(base64.b64encode(b"short").decode())


@pytest.mark.parametrize("raw,expected", [
    ("../../etc/passwd", "passwd"), ("C:\\Users\\x\\evil.jpg", "evil.jpg"), ("a\x00b.png", "ab.png"),
    ("<script>.pdf", "_script_.pdf"), ("", "unnamed"), ("....", "unnamed"), ("normal file (1).jpg", "normal file (1).jpg"),
])
def test_safe_filename(raw, expected):
    assert safe_filename(raw) == expected
