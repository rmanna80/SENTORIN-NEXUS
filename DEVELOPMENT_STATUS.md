# Development status

_Updated at each milestone. Test results are from actual runs; nothing here is estimated._

## Current state (2026-12-17, version 0.9.0)

All seven phases (0-6) are implemented, plus the later milestones below. All 15 capabilities of the vision document now exist in some form; `docs/BENCHMARK.md` states how far each goes. The system is an **engineering prototype**: it runs end to end on the
fictional demonstration cases, it is not validated for operational use.

| | |
|---|---|
| **Completed features** | Phases 0-6 and the milestones below; per-release detail in `CHANGELOG.md` |
| **Features in progress** | None |
| **Remaining features** | See "Remaining" below and `docs/ROADMAP.md` |
| **Architecture decisions** | `docs/architecture/overview.md` (ADR-1 to ADR-13), model choices in `docs/architecture/models.md` |
| **Test results** | Latest: "Milestone: security core from Panopticon" below |
| **Security issues** | "Open security issues" below; controls in `docs/security/controls.md` |
| **Known limitations** | `docs/KNOWN_LIMITATIONS.md` |
| **Next implementation tasks** | "Next tasks" below |

### Remaining (not implemented)
* No deployment that persists; TLS proxy configuration unexercised (the Docker stack is built and started in CI on every push)
* Real local language model validation (only an HTTP stub was used); semantic embeddings; larger / multilingual speech model
* Per-file sandboxed parsing; shared rate-limit store; PostgreSQL row-level security
* A per-device session list ("your sessions"; signing out ends all of a user's sessions); a setting that makes MFA mandatory
* Evidence deletion / retention workflow; `.eml` / `.msg` / `.pst` and archive formats; SSO / WebAuthn; observability exporters
* Statements compared with records; tables in scanned PDFs; redaction beyond exact details (nicknames, pictures, scans)
* A case written by a person who has not seen the detectors (the corpus added in 0.9.0 is a second source, not that);
  multi-worker and PostgreSQL load benchmarks; a 10,000-item run that includes photographs; GPU execution

### Open security issues
* No independent security assessment or penetration test has been performed.
* Parsers (Pillow, PyMuPDF, ffmpeg, Tesseract) run in the worker process without a per-file sandbox.
* MFA is optional for every role. Signing out ends every session of that user; there is no list of sessions per device.
* Rate limiting is per process. Case isolation is application-layer only.
* Objects written before 0.9.0 stay in their old format (plaintext, or whole-file NXV1) until
  `scripts/vault_reencrypt.py` is run; `scripts/verify_install.py` reports any that remain.
* Audit and custody logs are tamper-evident. Signed checkpoints catch a consistent rewrite up to the latest checkpoint,
  but not by someone who also holds the signing key, which the API and worker hold. Changes after the latest checkpoint
  (at most `NEXUS_CHECKPOINT_MINUTES`) and removal of the newest checkpoints show only against a checkpoint exported
  and kept elsewhere (`scripts/audit_checkpoint.py --export`).
* `pip-audit` could not audit `pillow` at the version installed in the development environment (not on PyPI under that
  version string); all other declared dependencies: no known vulnerabilities.

### Open decision for the owner
* **PyMuPDF is AGPL-3.0** (or a commercial licence from Artifex). It reads PDF text and metadata, renders pages (for OCR and
  previews) and removes text for redacted copies. Distributing Nexus with it means either releasing Nexus under the AGPL, buying the commercial
  licence, or replacing it with permissively licensed libraries (real work: redaction depends on it). The licence gate
  (`scripts/check_licenses.py`) lists it as open until this is decided.

### Next tasks
1. The PyMuPDF decision above.
2. Run the evaluation with a real local model on a GPU host and record the results.
3. Have a person who has not seen the detectors write a fictional case; evaluate blind.
4. Sandboxed parser processes.
5. Per-device sessions and a mandatory-MFA setting.
6. Commission an independent security review.

## Milestone: interviews run with ARGUS (2026-12-25, version 0.9.6)

NEXUS receives ARGUS interview records (what was asked, answered and noted) and refuses ARGUS measurements. Detail in
`docs/ARGUS_LINK.md`; entry in `CHANGELOG.md`.

Test results, from actual runs in the development container (Python 3.13, SQLite):
* `tests/integration/test_argus_interview_record.py`: 5 passed. With the upload check switched off, the two refusal
  tests fail, as they should.
* Whole suite: 180 passed, 5 failed, 11 errors. The 16 that do not pass are speech, vision-model and generated-demo-case
  tests that need local models and tools this container lacks; the same 16 fail on the code before this change.
* `ruff check .`: clean. Web: `tsc --noEmit` clean, `eslint` clean, `vitest` 10 passed.
* End to end (run from the ARGUS repository against `scripts/e2e_stack.sh`): a simulated interview's record sent
  from the ARGUS page, read on the evidence and timeline pages here, 16 of 16 checks.

Not done: no PostgreSQL run of the new tests, no Playwright test in `apps/web/e2e` for the new screens, no real
interview, no run across a network.

## Milestone: security core from Panopticon (2026-12-17, version 0.9.0)

What changed: `CHANGELOG.md` 0.9.0. Panopticon is the owner's other investigative-platform project; its signed audit
checkpoints, envelope encryption, cookie sessions, TOTP handling, licence gate and multi-case generator were brought
across, rewritten against Nexus's models, and tested here.

**Executed on 2026-12-17:**

| Check | Result |
|---|---|
| `pytest` SQLite / PostgreSQL 18 (local) | 182 passed / 178 passed, 4 skipped |
| New tests | checkpoints 10 (consistent rewrite of audit and of custody caught, deleted middle checkpoint, forged and changed keys), envelope 15 (bit flip, reorder, truncate, extend, moved object, wrong key, 32 MiB file in under 8 MiB of memory, legacy reads, re-encryption), cookie sessions 6 (CSRF required, sign-out revokes, renewal, sealed TOTP, replay refused), corpus 2, CSV and name rules 2. Three TOTP tests now hold the clock: one failed in a full run when a 30-second step ended mid-test |
| Migrations 0005 and 0006 on PostgreSQL | upgrade, downgrade to 0004, upgrade again: passed |
| Playwright (Chrome) | 5 passed, including the accessibility scan |
| Web: `tsc`, `eslint`, `vitest` (8) | clean |
| `ruff`, `mypy`, `bandit` medium+ | clean |
| Licence gate | Python: 74 runtime dependencies, 3 open (PyMuPDF and its two companion packages); npm: 38 production dependencies, all allowed |
| Second-source corpus (`evaluations/run_corpus.py`, seed 7, 10 cases, 87 files) | first run: full names 33 of 56; after the two fixes: 56 of 56, surnames 91 of 102, telephone numbers 12 of 12, e-mail addresses 2 of 2; 51 of 52 listed names belong to someone in the ground truth. Seed 11, 25 cases: 128 of 128 |
| Lantern Quay and Northgate evaluations | Lantern Quay: the evaluation test passed with its thresholds. Northgate (`run_records`): unchanged, 11 of 13 planted items, 6 not planted, 18 of 18 names. `run_records` had failed on a fresh checkout since 0.5.0 (it called a generator function that does not exist); fixed |

**Found on the way:** two PostgreSQL tests failed against a server set to local time (timestamps came back with a
local offset); sessions are now pinned to UTC. The web session check left a response unread, so the page never went
network-idle; the browser test caught it. A CSV file with a title line was parsed as garbage (see the changelog).
Who-contacts-whom tables came out in random order, so one browser test passed or failed by chance; fixed.

**Not done / not verified:** the corpus figures after the fixes were measured on material the fixes were written
against; the signing key and vault key live in the same environment as the services (no hardware key store); key
rotation was tested on small vaults only; no test of a very large disclosure package; the Docker job was not re-run
from here (CI runs it after the push).

## Milestone: production readiness and real data (2026-12-17, version 0.7.0)

What is and is not ready: `docs/PRODUCTION_READINESS.md`. Real-data results: `docs/REAL_DATA.md`.

**A correction to earlier entries in this file.** The GitHub Actions workflow failed on every commit from the first
one until 2026-12-17, at the dependency-audit step, before any test ran. Earlier milestones reported local test runs
accurately but never mentioned CI, and nobody was looking at it. It was fixed by the repository owner (PR #1) and is
now checked after every push.

**Executed on 2026-12-16/17:**

| Check | Result |
|---|---|
| `pytest` SQLite / PostgreSQL 16 (local) | 139 passed / 135 passed, 4 skipped |
| GitHub Actions `ci` on commit c2f348c | backend, web and docker jobs all passed |
| Docker: `scripts/deploy_test.sh` in CI | passed on its second run; the first found the image unbuildable |
| Migration 0002 -> 0003 on a populated PostgreSQL database | 90 originals, 3,342 rows, audit and custody chains identical before and after |
| Restore drill on PostgreSQL (local) and inside the containers (CI) | passed; smoke test also passed against the restored copy |
| Playwright (Chrome) | 5 passed, including the new accessibility scan (12 screens, both themes, no serious or critical violations) |
| `ruff`, `mypy`, `bandit` medium+, `npm audit` | clean / 0 vulnerabilities. `pip-audit` runs in CI and passes there; not run locally |
| Lantern Quay and Northgate evaluations | unchanged |
| Real public data (`evaluations/run_public.py`) | see `docs/REAL_DATA.md` |

**Not done / not verified:** no deployment that persists; TLS never exercised; no ClamAV signatures; the
deployment test processes two small files, not a case; real data covered ledgers, e-mail, PDFs and receipts only
(no call records, phone extractions, bank statements, audio or video); the four contradiction findings on real
e-mail were all false and that is not fixed; no penetration test, compliance assessment, pilot or human
accessibility test (none can be done from here).

## Milestone: tasks, briefing, disclosure, PDF tables (2026-12-12, version 0.6.0)

The four gaps named at the end of the 0.5.0 review. **Added:** `ActionItem` + migration 0003 and *Leads & Tasks*;
`agents/disclosure.py` and the disclosure panel on *Reports*; `agents/briefing.py` and *Case Briefing*; tables inside
text PDFs read as records and joined across pages.

**Executed on 2026-12-12 (2 CPU cores, no GPU):**

| Check | Result |
|---|---|
| `pytest` SQLite | 132 passed |
| `pytest` PostgreSQL 16 | 128 passed, 4 skipped |
| Playwright (Chrome) | 3 passed; the records test now also raises a task from a finding, closes it with an outcome, reads the briefing and downloads a disclosure package |
| Migration 0003 | `alembic upgrade head` and `downgrade 0002` run on SQLite and on PostgreSQL 16 (empty databases) |
| `ruff`; `mypy` (`nexus_core`, `security`); `bandit` medium+; web `tsc`, `eslint`, `vitest` (8), `next build` | clean |
| Lantern Quay and Northgate evaluations | unchanged (28 findings; 11 of 13) |

A defect found by the existing audit-integrity test during this work: the audit record for a new task was hashed
before the task had an id, which broke the audit chain. Fixed before commit; the disclosure test now asserts the
chain verifies after task and export events.

**Not done / not verified:** the migration was not run against a database holding data; `npm audit` / `pip-audit` not re-run; PDF table
reading tested only on PDFs generated by this project, never on a real statement, and not at all on scanned pages;
disclosure package tested at kilobyte scale only (it is built in memory); accessibility of the new screens not audited;
Docker still never built.

## Milestone: records, identifiers, e-mail (2026-12-11, version 0.5.0)

Prompted by running a second, larger fictional case through 0.4.0, walking the screens as different investigators, and
reviewing comparable products. Full account: `docs/PRODUCT_REVIEW_2026-12.md`.

**Added:** structured-record checks and *Records & Ledgers* screen; *Identifier Index*; e-mail header/body/quote separation;
`record_entry` and `message_sent` timeline kinds with filter and paging; text areas excluded from photo matching;
second case generator and evaluation. **Changed decision:** ADR-13 amended: names of people can be indexed, only when
`NEXUS_PERSON_INDEX=true` (default false until 0.7.1; on by default since, by the owner's decision of 2026-12-17).

**Executed on 2026-12-11 (2 CPU cores, no GPU):**

| Check | Result |
|---|---|
| `pytest` SQLite | 125 passed |
| `pytest` PostgreSQL 16 | 121 passed, 4 skipped |
| Playwright (Chrome) | 3 passed, including a new records / index / timeline test |
| `ruff`; `mypy` (`nexus_core`, `security`); `bandit` medium+ | clean |
| Web `tsc`, `eslint`, `vitest` (8), `next build` | clean |
| Lantern Quay evaluation | scores unchanged from 0.3.0; findings 26 -> 28 (two table outliers that verification used to reject), 52 of 52 citations valid |
| Northgate evaluation (`evaluations/run_records.py`) | 11 of 13 planted items reported; 17 findings, 6 not planted; 0 false same-scene links (12 before); 0 timeline gaps (167 before); 90 s for 98 files |

**Not done / not verified:** `npm audit` and `pip-audit` not re-run (no dependency changes); Docker still never built; the
record checks' thresholds were set on two fictional cases by the same author and have never seen a real ledger; the
identifier index was measured at 2,000 passages only; the person-name rules were measured on one fictional case (18 of 18)
and will do worse on real text; a statement is still not compared with records; accessibility of the two new screens not audited.

## Milestone: interface redesign (2026-12-08, version 0.4.0)

### Completed
Light default with dark switch (theme variables); grouped menu; help strip on every screen (`apps/web/lib/guides.ts`);
case overview with stages, next step and needs-attention list; collapsed findings; side panel closed by default;
technical-detail switch; larger type. No analysis behaviour changed; conflict findings use plainer wording.

### Test results (run on 2026-12-08; 2 CPU cores, no GPU)
* `pytest` SQLite: **117 passed**. Playwright: **2 passed**. Web `eslint`, `tsc`, `vitest` (8), `next build` clean. `ruff` clean.
* Not re-run for this milestone: PostgreSQL suite (no backend logic changed, two message strings only), evaluation, benchmarks.
* Not done: accessibility audit, colour-contrast measurement, testing in browsers other than Chrome, small-screen layout.
* A setup defect reported by the first outside install was fixed: an unquoted value in `.env.example`.

## Milestone: case model, replay, what-if, competing hypotheses (2026-12-07, version 0.3.0)

### Completed
* `agents/case_model.py`: case model (the "digital twin"), replay as of any moment, change history, what-if stress test,
  competing-hypothesis matrix. Four read-only API routes; *Case Model & Replay* screen; matrix on Hypothesis Review.
* Timeline intervals for day-only and hour-only times.
* A test exposed that reviews did not record the previous classification, which made replay inexact; reviews now record it.

### Test results (all run on 2026-12-07; 2 CPU cores, no GPU)
* `pytest` SQLite: **117 passed**. PostgreSQL 16: **113 passed, 4 skipped**.
* Playwright: **2 passed** (the workflow now also drives the matrix, a what-if and a replay). Web `eslint`, `tsc`, `next build` clean.
* `ruff` clean; `mypy` clean on `nexus_core` and `security` only.
* Not re-run in this milestone: the evaluation scorecard file (the synthetic-case tests that execute it passed), benchmarks,
  `bandit`, dependency audits, Docker, GPU, a real language model.

### Stated limits
Replay does not cover timeline, contradictions, anomalies or graph links (no history kept). What-if does not re-run detectors.
The matrix is lexical and has no totals by design. See `docs/KNOWN_LIMITATIONS.md`.

## Milestone: benchmark metrics and source dependency (2026-12-07, version 0.2.0)

### Completed
* Source-dependency detection and `source_dependency` findings; conservative grouping; written records only.
* Ten-metric scorecard in `evaluations/run.py`; live case metrics endpoint and overview panel (`agents/quality_metrics.py`).
* Planted dependency group in the fictional case; ground truth and tests; `docs/BENCHMARK.md`, `docs/CODE_TOUR.md`, screenshots.

### What went wrong on the way (kept for the record)
* First full run reported 10 dependency groups: text read from photographs and video frames was being compared, and a
  cue pattern matched inside words. Restricted to written records; fixed the pattern.
* Same wording with a different number was linking documents (including two planted *contradictions*). Links now need
  word-for-word sentences.
* Two pairs I had labelled independent share a sentence word for word. The labels were wrong and were corrected, which
  means the 11-of-11 dependency score is partly on labels revised after seeing output. Stated in `docs/BENCHMARK.md`.
* Browser test failed twice from a race with an identical input in the context panel; the test now waits for the page.

### Test results (all run on 2026-12-07; 2 CPU cores, no GPU)
* `pytest` SQLite: **115 passed**. PostgreSQL 16: **111 passed, 4 skipped**.
* Playwright: **2 passed**. Web `eslint`, `tsc` clean; `vitest` 8 passed; `next build` clean.
* `ruff` clean; `mypy` clean on `nexus_core` and `security` only.
* Scorecard: see `docs/BENCHMARK.md`. Time to verified finding and investigator acceptance rate: **not measured** (need investigators).
* Not run: Docker, GPU, a real language model, `bandit`/`pip-audit`/`npm audit` (last run 2026-12-04).

### Not built at that point (built in the 0.3.0 milestone above)
Counterfactual reasoning, case replay as of a date, side-by-side competing-hypothesis matrix, interval rendering on the timeline.

## Milestone: Phase 6 (evaluation, hardening, documentation)

### Completed
* Fictional "Lantern Quay" dataset: 50 photographs, 20 reports, 10 statements, 5 videos, 5 audio files, with planted
  inconsistencies, hard negatives and machine-readable ground truth (`datasets/ground_truth/lantern_quay.json`);
  one-command loader (`scripts/load_demo.py`).
* Evaluation framework (`evaluations/run.py`) and throughput benchmarks (`evaluations/benchmarks/throughput.py`).
* Documentation set: README, installation, testing, hardware, administrator and investigator guides, security controls,
  limitations, roadmap, model benchmarks, requirements traceability, API reference (87 operations), changelog.
* Next.js 15 -> 16.5 and Vitest 2 -> 5 to clear every `npm audit` advisory; ESLint moved to flat config.

### Changes made because evaluation showed a problem
* 16 false cross-image links from a shared stamp/label -> matched points must be spread across the frame.
* Temporary file names leaked into "referenced file" detection; attachment labels matched case-sensitively and against
  the referencing document itself -> fixed.
* Error-level analysis flagged 37 of 49 untouched images -> it no longer produces findings; visualisation only.
* 48 per-file inventory anomalies -> one aggregated finding. Findings on the demo case went from 128 to 24.
* PDF headings were glued to the following sentence, hiding a planted date conflict -> block-based text extraction.
* Concurrent search took a 2 s median -> per-case index cache (91 ms median under 8 concurrent sessions).
* 300-page PDF took 52 s -> table detection only on pages with vector drawings (2.8 s).
* The 10,000-document benchmark did not finish the timeline step in 15 minutes (quadratic file-name scan) -> one
  pattern match per sentence, restricted to items with a capture time; the full analysis now takes 180 s at that size.
* Re-analysis left stale contradictions and anomalies -> stale rows are removed and their findings superseded.
* **Trade-off, not a fix:** tightening the contradiction wording gate removed false positives but the detector no longer
  flags "alarm panel showed the rear door opened at 21:12" vs "I saw the rear door opened at 21:55". The browser test
  that asserted that conflict now asserts the colour conflict instead. Documented in `docs/KNOWN_LIMITATIONS.md`.

### Test results at this milestone (2 CPU cores, no GPU; all actually run on 2026-12-04)
* `pytest` on SQLite: **110 passed**
* `pytest` on PostgreSQL 16: **106 passed, 4 skipped** (the four synthetic-case evaluation tests run on their own SQLite installation)
* Playwright end-to-end on Next.js 16.5 (real Chrome, real API + worker, no mocks): **2 passed**
* Web: `eslint` clean (one rule, `react-hooks/set-state-in-effect`, disabled with a stated reason), `tsc` clean, `vitest` 8 passed, `next build` clean
* `ruff check .` clean; `mypy` clean on its configured scope (`nexus_core`, `security` - 13 files; the rest of the code is not type-checked)
* `bandit` (application code and scripts, medium severity and above): 0 findings; 3 medium findings in scripts were reviewed and annotated
  (fixed-URL checksum-verified downloads, a test-fixture path)
* `npm audit`: 0 vulnerabilities. `pip-audit` on declared dependencies: no known vulnerabilities, 1 package not auditable (above)
* Evaluation (`evaluations/results/latest.json`): see `docs/architecture/models.md`
* Benchmarks (`evaluations/results/benchmarks.json`): see `docs/deployment/hardware.md`
* **Not run:** Docker build, Compose stack, TLS proxy, any GPU path, any real language model, multi-worker load, PostgreSQL benchmarks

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
