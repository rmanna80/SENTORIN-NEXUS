# Administrator guide

## Roles

| Role | Can | Cannot |
|---|---|---|
| admin | manage users, system status, models, security events; read audit logs; create and archive cases; manage case members | read, download or analyse evidence - the role has no evidence permission, even inside a case it belongs to |
| supervisor | everything an investigator can, plus archive cases, approve reports, read audit logs | manage users |
| investigator | create cases, manage members, upload, download, export, annotate, run analysis, review findings, write hypotheses, create reports | approve reports, archive cases, read audit logs |
| analyst | read evidence, annotate, run analysis, write hypotheses, create reports | upload, download originals, review findings |
| viewer | read cases and evidence they are a member of | anything else |
| auditor | read and verify audit logs | read cases or evidence |

Every case action additionally requires **case membership** with a sufficient access level (lead, investigator, collaborator, viewer).
Adding a member is itself audit-logged. Administrators get no implicit access to case content.

## Accounts

*Team Management* (or `scripts/create_user.py`). Passwords: 12+ characters, three character classes, Argon2id hashed.
Lockout after 5 failed sign-ins for 15 minutes (configurable); unlock from Team Management. Users enrol TOTP MFA under *Settings*;
reset it from Team Management. Changing a role or deactivating a user revokes that user's sessions immediately.

## Keys and secrets

| Variable | Purpose | If lost / leaked |
|---|---|---|
| `NEXUS_SECRET_KEY` | signs session tokens | rotate: all sessions end |
| `NEXUS_VAULT_KEY` | wraps every vault object's own data key (NXV2 envelope), and encrypts backup archives | **lost = evidence unrecoverable.** Keep an offline copy. Change it with `scripts/vault_reencrypt.py` (below) |
| `NEXUS_AUDIT_SIGNING_KEY` | signs audit checkpoints | lost: checkpoints from then on are signed by a new key; list the old public key in `NEXUS_AUDIT_PREVIOUS_KEYS`. Leaked: generate a new one, and treat checkpoints signed after the leak as unproven |
| `POSTGRES_PASSWORD` | database | rotate in PostgreSQL and `.env` |

A production installation refuses to start without `NEXUS_VAULT_KEY` and `NEXUS_AUDIT_SIGNING_KEY`. Every object is then written in
the NXV2 format: its own random key, wrapped by the vault key; content in authenticated 1 MiB chunks bound to the object's name; file
names that are an HMAC of the content hash, so the disk does not show which known files the vault holds.

`python scripts/vault_reencrypt.py` (stop the workers and take a backup first; `--dry-run` to count) brings older objects up to date:
files stored before a key was set or in the earlier NXV1 format are re-encrypted and moved to opaque names, with a `processing` entry
in each item's chain of custody. To **change the vault key**: set the new key as `NEXUS_VAULT_KEY`, the old one in
`NEXUS_VAULT_PREVIOUS_KEYS`, run the tool (it re-wraps each file's key without re-encrypting the content), check
`python scripts/verify_install.py`, then remove the old key.

## Monitoring

* *System Administration*: database, vault size, disk, job counts, audit-chain status, model availability and measured latency, security events.
* `GET /api/v1/system/health` (unauthenticated liveness, no detail) and `GET /api/v1/system/status` (admin).
* Logs: API and worker log to stdout. Prometheus/OpenTelemetry exporters are not implemented.
* Watch for security events of kind `evidence_hash_mismatch` (critical), `evidence_quarantined`, `account_locked`, `access_denied`, `rate_limited`.

## Integrity routines

* Set `NEXUS_AUDIT_SIGNING_KEY` (`python scripts/generate_signing_key.py`; keep it with the other secrets, never in the
  database or its backups). The worker then signs a checkpoint of the audit log and every chain of custody every
  `NEXUS_CHECKPOINT_MINUTES` (5), and each backup signs one first and records it in its manifest.
* Weekly: *Audit Logs → Verify hash chain* (checks the chain and every signed checkpoint), then keep a copy of the newest
  checkpoint outside the system: `python scripts/audit_checkpoint.py --export` (print it, or write-once storage).
* Changing the signing key: put the old key's public half (`public_key_b64` in `security/checkpoints.py`, or the PEM from
  `GET /api/v1/audit/checkpoints/latest` converted to base64 DER) in `NEXUS_AUDIT_PREVIOUS_KEYS` so older checkpoints still verify.
* After any restore or storage incident: generate an *Evidence Integrity Report* for each active case (re-hashes every original).
* A custody chain or audit chain reported **BROKEN** means rows were altered outside the application. Treat as an incident.

## Models

*System Administration → Model management* lists each engine, version, licence, pinned checksum and measured usage.

| Task | Engine | Change it by |
|---|---|---|
| Object detection | YOLOX-tiny ONNX | replacing the file requires updating the pinned SHA-256 in `engines/vision/detect.py` (deliberate) |
| Scene text | PP-OCRv3 (bundled in `rapidocr-onnxruntime`) | package version pin in `pyproject.toml` |
| Document OCR | Tesseract | `NEXUS_OCR_LANG`, install language packs |
| Speech to text | Whisper tiny.en ONNX | `NEXUS_STT_PROVIDER`; `faster-whisper` + `NEXUS_WHISPER_MODEL_PATH` for larger or multilingual models (not exercised in tests) |
| Language model | none by default | `NEXUS_LLM_PROVIDER=ollama`, `NEXUS_OLLAMA_URL` (loopback/private only), `NEXUS_OLLAMA_MODEL`. Not exercised with a real model |

Model versions are recorded on every invocation and in every report, so results are reproducible against a known configuration.
Re-run `python -m evaluations.run` after changing any engine and compare with `evaluations/results/latest.json`.

## Capacity

Add workers (`python -m apps.worker` or `--scale worker=N`); each is a separate process and loads its own copy of the models
(about 1 GB resident each, measured). Photographs dominate processing time. See `docs/deployment/hardware.md`.

## Retention and deletion

Case archiving makes a case read-only for uploads. **Deletion of evidence is not implemented** in the UI or API: retention rules differ by
jurisdiction and deletion must be an explicit, audited, policy-driven procedure. The custody vocabulary already includes `deletion` for when it is built.

## Before any operational use

Independent security assessment, legal review of evidence-handling and retention rules in your jurisdiction, CJIS Security Policy
assessment where applicable, validation of every engine on your own representative data, and investigator training on the limitations.
