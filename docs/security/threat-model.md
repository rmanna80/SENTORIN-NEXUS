# SENTORIN NEXUS — Threat model

Method: assets → trust boundaries → STRIDE per boundary → mitigations with their status.
"Tested" means an automated test in `tests/` exercises the control. "Not implemented" items
are real gaps, listed so that nobody assumes otherwise.

## Assets

| Asset | Why it matters |
|---|---|
| A1 Original evidence bytes | Integrity and confidentiality; admissibility depends on it |
| A2 Chain-of-custody and audit logs | Integrity; they are how A1's handling is proven |
| A3 Derived analysis (findings, transcripts, graph) | Integrity; wrong or planted analysis misdirects an investigation |
| A4 Case membership and credentials | Confidentiality gatekeeper for everything else |
| A5 Vault encryption key, token signing key | Compromise defeats at-rest encryption / authentication |

## Trust boundaries

1. Browser ↔ API (network)
2. **Evidence content ↔ everything** (uploaded files are attacker-controlled input)
3. API/worker ↔ database and vault (host)
4. Analysis engines ↔ optional local language model
5. Host ↔ outside world (should be: nothing)

## Threats and controls

| # | Threat (STRIDE) | Control | Status |
|---|---|---|---|
| T1 | Credential stuffing / brute force (S) | Argon2id hashes; per-IP and per-account login rate limits; lockout after N failures; uniform error and timing for unknown users | Implemented, tested |
| T2 | Stolen session token (S) | 30-minute tokens, 12-hour session cap, `token_version` revocation on logout / password change / role change / deactivation; token never in URLs or cookies | Implemented, tested |
| T3 | Second factor bypass (S) | TOTP (RFC 6238); MFA-pending token cannot call any API; code attempts rate-limited | Implemented, tested |
| T4 | Broken access control / IDOR (E, I) | Every case-scoped endpoint resolves the case through `case_for()` (role permission ∧ case membership); non-members get 404; org admins have no implicit case access | Implemented, tested across ~40 endpoints |
| T5 | Cross-case leakage through search or the assistant (I) | Retrieval takes a mandatory `case_id`; cross-case search iterates only over the caller's memberships; citations are verified to belong to the same case | Implemented, tested |
| T6 | SQL injection (T, I) | SQLAlchemy bound parameters only; no string-built SQL from request data | Implemented, tested with injection strings |
| T7 | XSS (T, I) | React escaping; no `dangerouslySetInnerHTML`; strict CSP on UI and API; uploaded filenames sanitised; evidence is never rendered as HTML | Implemented; CSP verified by e2e (no external requests) |
| T8 | CSRF (S) | The web app's session is an HttpOnly, SameSite=Strict cookie; every state-changing request through it must carry an X-CSRF-Token derived from the session (constant-time check); API clients use bearer headers, which browsers never send by themselves; CORS allow-list with explicit origins | Implemented, tested |
| T8a | Session token stolen through script injection (I) | The token is never visible to JavaScript (HttpOnly cookie); the CSRF token is held in memory only; cached data is cleared at sign-out | Implemented, tested |
| T8b | TOTP secret or code reuse (S) | TOTP seeds sealed under the vault key, bound to their user; each code accepted once (RFC 6238 §5.2) | Implemented, tested |
| T9 | Malicious file: wrong type, polyglot (T, E) | Content sniffing; extension mismatch recorded; unsupported content quarantined | Implemented, tested |
| T10 | Decompression / pixel bombs (D) | OOXML ratio, size and member limits; image pixel budget checked from header; PDF page limit; upload size limit; video frame budget | Implemented, tested |
| T11 | Archive path traversal (T) | OOXML member names checked; storage keys never derive from user input; vault path-escape check | Implemented, tested |
| T12 | Malicious document parsing / active content (E) | Parsers never execute macros/JS/embedded files; active content flagged; browser never receives original documents (server-side rasterisation); media re-encoded for preview | Implemented, tested. **Residual:** parser memory-safety bugs (PyMuPDF, Pillow, FFmpeg). Sandboxing (below) limits impact |
| T13 | Malware in evidence (T) | Local ClamAV scan when installed; "not scanned" recorded when absent; policy switch to require a scan | Implemented; scanner path not exercised in CI (no ClamAV there) |
| T14 | SSRF / exfiltration by the application (I) | No code path fetches a URL from evidence or user input; the only outbound client is the optional LLM client, which refuses non-loopback/non-private addresses; Compose `internal` network has no route out | Implemented, tested |
| T15 | **Prompt injection through evidence** (T, E) | Evidence text is data: default answer path is extractive (no model to instruct); instruction-like text is detected and flagged; with an LLM, sources are delimited, the model has no tools, and output is discarded unless each sentence passes citation verification | Implemented, tested (including a hostile model stub) |
| T16 | Model output manipulation / fabricated findings (T) | Verification Analyst: same-case evidence, passage ownership, verbatim quote, locator bounds; unsupported findings are not stored; no numeric confidence shown | Implemented, tested |
| T17 | Evidence tampering at rest (T) | Write-once originals; SHA-256 re-verified before processing, during analysis, on demand and in the integrity report; AES-GCM authentication when encryption is on | Implemented, tested |
| T18 | Log tampering (T, R) | Append-only DB triggers; hash chains over audit and per-evidence custody logs; verification endpoint | Implemented, tested. Signed checkpoints (key outside the database) catch a chain rewritten wholesale before the newest checkpoint. **Residual:** events after the newest checkpoint (one interval, default 5 min), and deletion of the newest checkpoints → export the newest checkpoint externally |
| T19 | Repudiation of actions (R) | Audit entry for sign-in, case, evidence, analysis, review, report, export and administration actions; custody entry for every evidence touch | Implemented, tested |
| T20 | Unauthorized export (I) | Separate `evidence.download` / `evidence.export` permissions; every download/export audit- and custody-logged; reports stamped DRAFT until approved | Implemented, tested |
| T21 | CSV/formula injection in exports (T) | Leading `= + - @` neutralised in CSV exports | Implemented, tested |
| T22 | Denial of service (D) | Request rate limit; per-file limits; job attempt limits; heartbeat reaping of dead workers | Implemented. **Residual:** rate limiter is per-process |
| T23 | Secrets disclosure (I) | Secrets only from environment; production refuses to start without a signing key; `.env` git-ignored; health endpoint reveals nothing | Implemented |
| T24 | Dependency vulnerabilities (T, E) | `pip-audit`, `npm audit`, `bandit` in CI | Configured in CI; see DEVELOPMENT_STATUS.md for the last local results |
| T25 | Privilege escalation by an administrator (E) | Admin role has no evidence permissions and no implicit membership; adding anyone to a case is audit-logged; self-demotion/deactivation blocked | Implemented, tested |

## Gaps (not implemented)

* **Process-level sandboxing of parsers.** Mitigated today by container hardening in
  `docker-compose.yml` (read-only root, dropped capabilities, no-new-privileges, internal
  network) but parsers run in the worker process, not in a per-file seccomp/gVisor/bubblewrap sandbox.
* **TLS** is delegated to the reverse proxy (`infrastructure/deployment/Caddyfile`); the API itself speaks HTTP on localhost.
* **OIDC / SSO**, hardware-backed key storage (HSM/TPM), and key rotation tooling for the vault key.
* **Encrypted backups**: the vault is encrypted at rest when a key is set, but the database dump produced by
  `scripts/backup.py` is encrypted with the same key only when that key is configured.
* **Row-level security in PostgreSQL**: isolation is enforced in the application layer.
* **Shared rate limiting** across multiple API processes.
* **Formal penetration test and independent security assessment** — required before any pilot.

## Compliance

Nothing in this repository makes a deployment CJIS-compliant. Local hosting is not
compliance. Before deployment an agency must assess the applicable FBI CJIS Security
Policy areas (access control, identification and authentication incl. advanced
authentication, audit and accountability, media protection, encryption with
FIPS 140-validated modules, personnel security, incident response, configuration
management) and its jurisdiction's evidence, privacy and retention law. Known deltas:
the cryptographic library is not run in a FIPS-validated mode; session inactivity lock,
password history and SSO are not implemented.
