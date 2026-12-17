# Security controls

Status vocabulary: **tested** = exercised by an automated test in this repository; **implemented** = in the code, no dedicated test;
**not implemented** = a gap. The threat model (`threat-model.md`) explains why each exists.

| Control | Where | Status |
|---|---|---|
| Role-based access control | `security/authorization.py` (`ROLE_MATRIX`) | tested |
| Case-level access control, least privilege | `case_for()`; membership levels | tested |
| Multi-factor authentication (TOTP) | `security/authn.py`, `/auth/mfa*` | tested (RFC 6238 vectors + flow) |
| Secure session management, expiry, revocation | 30-min tokens, 12-h cap, `token_version` | tested |
| Password hashing (Argon2id) and policy | `security/authn.py` | tested |
| Account lockout | `/auth/login` | tested |
| Rate limiting | per-IP global, per-IP and per-account login, per-user MFA | tested (single process) |
| Input validation | Pydantic models on every body; bounded lengths | tested |
| Encryption at rest | NXV2 envelope: per-object data key wrapped by the vault key; STREAM-chunked AES-256-GCM bound to the storage key; HMAC object names; required in production (`security/envelope.py`) | tested: chunk boundaries, bit flips, reordering, truncation, extension, moved files, wrong key, flat memory at 32 MiB |
| Key change and legacy objects | `scripts/vault_reencrypt.py`: plaintext/NXV1 → NXV2 with renaming and custody entries; key change by re-wrapping data keys only | tested |
| Encryption in transit | reverse proxy TLS (`Caddyfile`) | not exercised here |
| Secrets management | environment only; production refuses to start without a signing key | implemented |
| Secure file upload handling | content sniffing, limits, bombs, traversal, quarantine | tested |
| Malware scanning | ClamAV when installed; "not scanned" recorded otherwise | implemented (no scanner in the test environment) |
| Sandboxed evidence processing | container hardening only (read-only root, no capabilities, internal network) | **partial** - no per-file sandbox |
| Database isolation | separate network in Compose; app-layer tenant and case scoping | implemented; no PostgreSQL row-level security |
| Encrypted backups | `scripts/backup.py` | tested |
| Recovery procedures | `scripts/backup.py restore`, documented in `install.md` | tested |
| Dependency vulnerability scanning | `pip-audit`, `npm audit` in CI | configured; last local results in `DEVELOPMENT_STATUS.md` |
| Static security analysis | `bandit`, `ruff` security rules | run locally: no medium/high findings |
| Security monitoring | `security_events` table and admin view | implemented |
| Tamper-evident audit records | hash chains + append-only triggers | tested (including trigger bypass) |
| Web session in an HttpOnly cookie, CSRF token on changes | `apps/api/deps.py`, `apps/api/routers/auth.py`, `apps/web/lib/api.ts` | tested (`tests/security/test_session_cookies.py`, Playwright) |
| TOTP seeds sealed, codes single-use | `security/authn.py` (`seal_totp_secret`, `totp_step`) | tested |
| Dependency licence gate | `license-policy.json`, `scripts/check_licenses.py`, `apps/web/scripts/check-licenses.mjs`, in CI | run; PyMuPDF flagged (AGPL, decision open) |
| Signed audit checkpoints | ECDSA P-256 signatures over the audit head and every custody head, key outside the database (`security/checkpoints.py`); checkpoints append-only and linked; unknown keys refused | tested: consistent rewrite of an audit event and of a custody chain, deleted and forged checkpoints, key change |
| SQL injection | bound parameters only | tested |
| Cross-site scripting | React escaping, CSP, no HTML rendering of evidence | implemented; e2e asserts no external requests and no console errors |
| Cross-site request forgery | no cookies | by design |
| Path traversal | sanitised names, content-addressed keys, vault escape check | tested |
| Malicious document parsing | no execution of active content; server-side rasterisation | tested |
| Decompression bombs | zip ratio/size, pixel budget, page and frame limits | tested |
| Server-side request forgery | no user-controlled fetch; LLM client loopback/private only | tested (`test_reasoning.py`) |
| Prompt injection through evidence | data-only handling, detection, withheld from any model, output verification | tested |
| Cross-case AI data leakage | per-case index, per-case retrieval, citation same-case check | tested |
| Unauthorized evidence export | permission + audit + custody; draft stamping | tested |
| Model output manipulation | Verification Analyst gate; no model tools | tested with a hostile stub |
| Data exfiltration | no outbound code paths; internal network; CSP `connect-src` limited to the API | tested (UI), by construction (API) |

The AI components cannot execute commands, read arbitrary files or contact services: no such tool exists in the codebase.
