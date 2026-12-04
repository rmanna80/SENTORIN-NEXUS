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

## Milestone: Phase 2 (investigative intelligence), Phase 3 (advanced reasoning), Phase 4 (multimedia), Phase 5 (enterprise hardening)

### Completed
* **Phase 2** - cross-image analysis (perceptual-hash + descriptor prefilter, ORB/RANSAC verification, aligned change regions,
  shared distinctive OCR text); evidence knowledge graph with observed vs hypothetical edges, paths, components, clusters,
  missing-link suggestions and investigator edge review; timeline reconstruction (time-zone assumptions recorded, conflicts,
  unaccounted intervals, unplaced expressions); contradiction detection; missing-evidence detection; inventory reconciliation;
  robust statistical outliers; structured findings with review workflow, revision history and supersession.
* **Phase 3** - orchestration of the 16-step workflow as chained jobs (pause / resume / cancel / repeat / idempotent start);
  Hypothesis Analyst; Skeptic Analyst; Verification Analyst gate on every finding and answer; incremental re-analysis
  (affected findings flagged, superseded findings kept); optional local LLM client with loopback/private-only enforcement.
* **Phase 4** - audio: Whisper tiny.en ONNX (sherpa-onnx) with pause-based segmentation, investigator transcript correction;
  video: frame sampling, three-signal scene detection, keyframe OCR/detection, repeated-segment candidates, audio track
  transcription; multimedia search with frame/time citations; geospatial data from EXIF GPS and written coordinates.
* **Phase 5** - twelve report types with PDF / DOCX / CSV / JSON export, draft marking and approval; model inventory and
  usage statistics; security event log; encrypted, verifiable backup and restore (`scripts/backup.py`); archived-case read-only.

### Changes made because testing showed the first choice was not good enough
* Tesseract missed small scene text in cluttered photographs -> PP-OCRv3 (ONNX) is now the scene-text engine; Tesseract is kept for scanned pages.
* PocketSphinx produced unusable transcripts (9% word recall on the test clip) -> Whisper tiny.en ONNX is now the default speech engine.
* Histogram-only scene detection missed cuts between similarly coloured scenes -> pixel-difference and perceptual-hash signals added.
* Running the suite on PostgreSQL exposed column lengths SQLite does not enforce -> migration `0002`.

### Test results at this milestone (same sandbox: 2 CPU cores, no GPU)
* `pytest` on SQLite: **105 passed** (1 min 50 s)
* `pytest` on PostgreSQL 16: **105 passed**
* `alembic upgrade head` + `alembic check` clean on SQLite and PostgreSQL; downgrade to base verified on SQLite
* Backup -> tamper/truncation/wrong-key detection -> restore -> integrity verification: automated on SQLite (encrypted and
  unencrypted); run by hand on PostgreSQL with `pg_dump`/`psql` (passed)
* Web: `vitest` 8 passed, `next lint` clean, `tsc` clean, `next build` clean; Playwright 2 passed
* `ruff check .` clean
