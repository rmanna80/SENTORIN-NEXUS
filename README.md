# SENTORIN NEXUS

**Investigative intelligence and evidence analysis — local-first.**
_Every detail matters. Every connection counts._

NEXUS turns a case's photographs, documents, recordings and records into structured, searchable,
cross-referenced and *cited* material, so an investigator can find overlooked details, conflicting
statements, missing items and timeline problems faster. It assists an investigator's judgement.
It does not replace it, and it does not decide anything about people.

> **Status: engineering prototype (0.1.0).** Not a validated production law-enforcement system. No independent
> security assessment. No compliance claim of any kind (including CJIS). The Docker deployment has never been built.
> Read [`docs/KNOWN_LIMITATIONS.md`](docs/KNOWN_LIMITATIONS.md) before relying on anything here.
> Use only fictional or properly authorised data.

## What it does

* **Evidence vault** - content-identified uploads, SHA-256, write-once originals, optional AES-256-GCM at rest, quarantine,
  hash-chained append-only chain of custody and audit log.
* **Local analysis** - scene-text OCR and object detection on photographs, document parsing with page-level provenance,
  speech-to-text, video keyframes; all on the machine, CPU-only, no outbound connections.
* **Cross-evidence intelligence** - contradictions between statements, timeline conflicts and gaps, missing attachments and
  inventory mismatches, statistical outliers, photographs of the same scene, shared markings, an evidence graph and map.
* **Source dependency** - documents that share sentences word for word, are copies, or say they rely on one another are
  grouped, so repetition is not mistaken for corroboration.
* **Quality metrics** - coverage, citation accuracy, unsupported claims, reviewer acceptance and time to verification per case;
  a ten-metric benchmark scorecard. Nothing is measured about people or case outcomes.
* **Findings you can check** - every finding cites the exact page, region, frame or transcript segment, lists other
  explanations and how to verify it, and stays *unverified* until a person reviews it. Corrections are never overwritten.
* **Hypothesis review, Skeptic and cited assistant** - support and conflicts for a theory, claim by claim; answers quoted
  from the evidence, with a plain "the evidence does not cover this" when it does not.
* **Case model, replay and what-if** - the case as one structured model; what was known on any past date and every change since;
  a stress test showing which findings and theory claims survive if an item is excluded or its clock is wrong.
* **Competing explanations** - every recorded theory against the same evidence, showing which items actually tell them apart.
* **Reports** - twelve types, PDF/DOCX/CSV/JSON, draft-stamped until approved, every export logged.

![Case overview](docs/screenshots/02_case_overview.png)

More screens: [`docs/screenshots/`](docs/screenshots/).

## What it will not do

Determine guilt · score or rank people · recommend arrest · identify anyone biometrically · track a person through video ·
infer intent or deception · contact any outside service · invent a confidence percentage.

## Quick start (local processes)

Requirements: Linux, Python 3.11+, Node.js 20.9+, `tesseract-ocr`, `ffmpeg`.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
python scripts/fetch_models.py                 # ~120 MB, checksum-verified; the only step that needs the internet
cp .env.example .env                           # set NEXUS_SECRET_KEY; see docs for NEXUS_VAULT_KEY
set -a && . ./.env && set +a                   # settings are read from the environment
alembic upgrade head
python scripts/load_demo.py                    # fictional "Lantern Quay" case; prints a demo sign-in once (about 4 min on 2 cores)
uvicorn apps.api.main:app --port 8000 &        # API
python -m apps.worker &                        # background worker
cd apps/web && npm ci && npm run build && npm start   # UI on http://localhost:3000
```

Full instructions, Docker Compose, air-gapped installation, backup and restore: [`docs/deployment/install.md`](docs/deployment/install.md).

## Verified state

Run in the development environment (2 CPU cores, no GPU); backend suites on 2026-12-07/08, browser tests on 2026-12-08:

| Check | Result |
|---|---|
| `pytest` (SQLite) | 117 passed |
| `pytest` (PostgreSQL 16) | 113 passed, 4 skipped (the synthetic-case evaluation runs once, on its own SQLite installation) |
| Browser end-to-end (Playwright, real Chrome, real API and worker, no mocks) | 2 passed |
| Web: `eslint`, `tsc`, `vitest` (8), `next build` | clean |
| `ruff`, `mypy` (`nexus_core`, `security` only), `bandit` (medium and above) | clean |
| `npm audit`; `pip-audit` on declared dependencies | 0 known vulnerabilities (one package could not be audited - see status) |
| Docker build / Compose | **not run** |

Evaluation on the fictional case (small samples; baselines, not field accuracy - [`docs/architecture/models.md`](docs/architecture/models.md)):
contradictions precision 1.0 / recall 0.83, cross-image links 1.0 / 1.0, missing evidence 4 of 4 with no false positives,
44 of 44 text labels read, all 50 finding citations valid, source dependency 11 of 11 document pairs, 4 of 4 correct abstentions, speech word error rate 0.185 on synthetic speech.

## Documentation

| | |
|---|---|
| Architecture, decisions | [`docs/architecture/overview.md`](docs/architecture/overview.md) |
| Database schema and ERD | [`docs/architecture/database.md`](docs/architecture/database.md) |
| Models and benchmark results | [`docs/architecture/models.md`](docs/architecture/models.md) |
| Requirements traceability | [`docs/architecture/requirements.md`](docs/architecture/requirements.md) |
| Installation, testing | [`docs/deployment/install.md`](docs/deployment/install.md), [`docs/deployment/testing.md`](docs/deployment/testing.md) |
| Hardware and measured throughput | [`docs/deployment/hardware.md`](docs/deployment/hardware.md) |
| Administrator guide | [`docs/deployment/admin_guide.md`](docs/deployment/admin_guide.md) |
| Investigator guide | [`docs/investigator_guide/guide.md`](docs/investigator_guide/guide.md) |
| Security | [`SECURITY.md`](SECURITY.md), [`docs/security/threat-model.md`](docs/security/threat-model.md), [`docs/security/controls.md`](docs/security/controls.md) |
| API | [`docs/api/README.md`](docs/api/README.md), [`docs/api/openapi.json`](docs/api/openapi.json) |
| Benchmark metrics and how to prove them | [`docs/BENCHMARK.md`](docs/BENCHMARK.md) |
| How to read the code | [`docs/CODE_TOUR.md`](docs/CODE_TOUR.md) |
| Limitations, roadmap, status | [`docs/KNOWN_LIMITATIONS.md`](docs/KNOWN_LIMITATIONS.md), [`docs/ROADMAP.md`](docs/ROADMAP.md), [`DEVELOPMENT_STATUS.md`](DEVELOPMENT_STATUS.md) |

## Repository layout

```
apps/api  apps/worker  apps/web     FastAPI service, job worker, Next.js UI
nexus_core  security                configuration, schema, vault, jobs; authentication, authorization, audit
engines                             metadata, vision, documents, audio, video, timeline, anomalies, reasoning, retrieval, reporting
agents                              pipeline coordinators and analysts (deterministic orchestration; no autonomous actions)
datasets  evaluations               fictional case generator + ground truth; evaluation and benchmarks
database  infrastructure  scripts   migrations; Docker and proxy configuration; operational scripts
tests                               unit, integration, security, end-to-end
```

All demonstration data is fictional and generated by `datasets/synthetic/generate.py`. No licence has been chosen for this repository yet.
