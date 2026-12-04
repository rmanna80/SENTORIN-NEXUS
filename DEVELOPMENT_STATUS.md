# Development status

_Updated at each milestone. Test results are from actual runs; nothing here is estimated._

## Milestone: Phase 0 (foundation) + Phase 1 (functional MVP)

### Completed
* Repository structure, packaging (`pyproject.toml`), configuration (`nexus_core/config.py`, `.env.example`)
* Database schema: 42 tables (`nexus_core/models.py`), Alembic migration `0001`, generated ERD (`docs/architecture/database.md`)
* Append-only audit and chain-of-custody logs (DB triggers + hash chains)
* Authentication: Argon2id, signed session tokens with revocation, TOTP MFA, lockout, rate limits
* Authorization: role permissions ∧ case membership (`security/authorization.py`)
* Case management API and UI
* Evidence vault: content-addressed write-once originals, optional AES-256-GCM at rest, SHA-256, quarantine,
  exact-duplicate detection, derived artifacts, on-demand integrity verification
* Upload validation: content sniffing, pixel/zip bombs, traversal, active-content flags, optional ClamAV
* Durable job queue and worker (`nexus_core/jobs.py`, `apps/worker`)
* Image pipeline with real local models: PP-OCRv3 scene-text OCR (full + tiled), YOLOX-tiny object detection
  (full + tiled), quality, colours, perceptual hashes, EXIF/GPS, preliminary integrity checks, ELA artifact
* Document pipeline: PDF (native text + OCR fallback), DOCX, TXT, CSV, XLSX, JSON; page/passage provenance;
  entity extraction; rule-based classification; extractive summary
* Hybrid retrieval (BM25 + hashed n-gram vectors) and the cited case assistant with abstention
* Web application: sign-in (+MFA), command center, cases, case workspace with resizable context panel,
  evidence vault, image examination workspace, document/media viewers, source preview from citations
* CI workflow (lint, type check, security scans, migrations, tests on SQLite and PostgreSQL, web build)

### Test results at this milestone (run in the development sandbox: 2 CPU cores, no GPU)
* `pytest` on SQLite: **65 passed**
* `pytest` on PostgreSQL 16: **65 passed**
* `ruff check .`: clean
* `tsc --noEmit` and `next build`: clean
* Playwright end-to-end (real Chrome, real API + worker, no mocks): **2 passed**
* `alembic upgrade head` applied on SQLite and PostgreSQL 16

### Architecture decisions
See `docs/architecture/overview.md` (ADR-1 … ADR-13).

### Known limitations at this milestone
See the Gaps section of `docs/security/threat-model.md`. Docker images and Compose file are written but
were **not built or run** in the development sandbox (no Docker daemon available).
