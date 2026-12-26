# SENTORIN NEXUS

**Investigative intelligence and evidence analysis — local-first.**
_Every detail matters. Every connection counts._

NEXUS turns a case's photographs, documents, recordings and records into structured, searchable,
cross-referenced and *cited* material, so an investigator can find overlooked details, conflicting
statements, missing items and timeline problems faster. It assists an investigator's judgement.
It does not replace it, and it does not decide anything about people.

> **Status: engineering prototype (0.1.0).** Not a validated production law-enforcement system. No independent
> security assessment. No compliance claim of any kind (including CJIS). The Docker deployment is built and tested in CI but has never been deployed for real use. See [`docs/PRODUCTION_READINESS.md`](docs/PRODUCTION_READINESS.md).
> Read [`docs/KNOWN_LIMITATIONS.md`](docs/KNOWN_LIMITATIONS.md) before relying on anything here.
> Use only fictional or properly authorised data.

## What it does

* **Evidence vault** - SHA-256, write-once originals, quarantine; envelope encryption at rest (required in production): every file
  its own key, streamed in authenticated chunks, file names that do not reveal content hashes, key change without
  re-encrypting files; hash-chained append-only chain of custody and audit log with **signed checkpoints** (key outside the database).
* **Local analysis** - scene-text OCR and object detection on photographs, document parsing with page-level provenance,
  speech-to-text, video keyframes; all on the machine, CPU-only, no outbound connections.
* **Cross-evidence intelligence** - contradictions between statements, timeline conflicts and gaps, missing attachments and
  inventory mismatches, statistical outliers, photographs of the same scene, shared markings, an evidence graph and map.
* **Records and ledgers** - spreadsheets of payments, calls and messages, and tables inside text PDFs such as statements, are read as tables. Cited findings for amounts
  bunched just under a limit, an identifier recorded twice, one account or telephone number under two names, a record's
  creator approving its entries, calls that repeatedly precede entries, and a document that disagrees with the record.
* **Unit workspace** - the system laid out for a kind of investigation: which screens to use in what order, which
  evidence such cases usually hold and whether this case has it, and what the system will not do.
* **Messages & contacts** - message exports read as conversations in time order, each message tied to its row, and
  who-contacts-whom tables for call logs. Counts and order only; nothing interprets what was said.
* **Interviews run with ARGUS** - a case can issue a reference for an ARGUS session and receive its interview record:
  what was asked, answered and noted, and when. ARGUS's pulse, face and voice measurements are refused at upload
  (`docs/ARGUS_LINK.md`).
* **Redacted copy for release** - enter the details to protect; the disclosure package is reproduced with them removed
  from text and PDF pages, and files that cannot be checked by reading are withheld and listed.
* **Identifier index** - every telephone number, e-mail address, account, organisation, reference number and name of
  a person in the evidence, with each passage that mentions it and what is mentioned alongside. Names are found by
  pattern, so an entry is a lead to check; `NEXUS_PERSON_INDEX=false` leaves them out.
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
* **Leads and tasks** - what people have decided needs doing, raised from a finding or on its own, with owner, due date
  and a required written outcome. The analysis never creates one.
* **Case briefing** - for someone joining a case: what to read first and why, what is unresolved, decided, missing and still to do.
* **Disclosure package** - one zip of every original, a hash list checkable with `sha256sum -c`, the custody log and every
  finding whatever its review status. Complete by design; the export is recorded against every file.
* **Reports** - twelve types, PDF/DOCX/CSV/JSON, draft-stamped until approved, every export logged.

![Case overview](docs/screenshots/02_case_overview.png)

More screens: [`docs/screenshots/`](docs/screenshots/).

## What it will not do

Determine guilt · score or rank people · recommend arrest · identify anyone biometrically · track a person through video ·
infer intent or deception · contact any outside service · invent a confidence percentage.

## Quick start (local processes)

Requirements: Linux, Python 3.11+, Node.js 20.9+, `tesseract-ocr`, `ffmpeg`. The demo case generator also needs `espeak-ng` (it synthesises the
fictional voice recordings) and `fonts-dejavu-core`: `sudo apt install -y tesseract-ocr ffmpeg espeak-ng fonts-dejavu-core`.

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

To open NEXUS from another address than `localhost` (this machine's network address, or another device), set
`NEXT_PUBLIC_API_URL` to the API at that address and add the page's address to `NEXUS_CORS_ORIGINS`, both in `.env`; rebuild
the web app; and start the API with `--host 0.0.0.0` so it listens beyond `localhost` (this also exposes it to your network).
Under WSL 2, other devices reach it only with mirrored networking or a Windows port forward.

To update a local installation: `git pull`, `pip install -e ".[dev]"`, `alembic upgrade head`, restart the API and the worker, and
rebuild the web app (`npm ci && npm run build`, then `npm start`).

Full instructions, Docker Compose, air-gapped installation, backup and restore: [`docs/deployment/install.md`](docs/deployment/install.md).

## Verified state

Run in the development environment (2 CPU cores, no GPU) on 2026-12-17, version 0.9.0:

| Check | Result |
|---|---|
| `pytest` (SQLite) | 182 passed |
| `pytest` (PostgreSQL 18, local; CI uses 16) | 178 passed, 4 skipped (the synthetic-case evaluations run once, on their own SQLite installation) |
| Browser end-to-end (Playwright, real Chrome, real API and worker, no mocks) | 5 passed, including an automated accessibility scan |
| Web: `eslint`, `tsc`, `vitest` (8), `next build` | clean |
| `ruff`, `mypy` (`nexus_core`, `security` only), `bandit` (medium and above) | clean |
| `npm audit`; `pip-audit` (in CI) | 0 known vulnerabilities; passes |
| Licence gate (`scripts/check_licenses.py`, `npm run licenses`) | passes; PyMuPDF (AGPL-3.0) recorded as an open decision |
| Docker build / Compose (`scripts/deploy_test.sh`, in CI on every push) | passes: build, start, hardening checks, smoke test, backup, restore drill, restart |

Evaluation on the fictional case (small samples; baselines, not field accuracy - [`docs/architecture/models.md`](docs/architecture/models.md)):
contradictions precision 1.0 / recall 0.83, cross-image links 1.0 / 1.0, missing evidence 4 of 4 with no false positives,
44 of 44 text labels read, all 52 finding citations valid, source dependency 11 of 11 document pairs, 4 of 4 correct abstentions, speech word error rate 0.185 on synthetic speech.

Real public data (a 159,243-row city ledger, 2,364 real e-mails, 11 PDFs with answer keys, 40 scanned receipts): results, what broke and what
is still wrong are in [`docs/REAL_DATA.md`](docs/REAL_DATA.md); `python -m evaluations.run_public` repeats them.

Second-source corpus (Panopticon's generator, 10 cases, 87 files; `python -m evaluations.run_corpus`): telephone numbers 12 of 12, e-mail addresses 2 of 2; full names 33 of 56 on the first run, 56 of 56 after the two fixes it led to (role labels such as *Victim:*, and CSV files with a title line). The fixes were written against this corpus, so the second figure is a regression baseline; see [`docs/KNOWN_LIMITATIONS.md`](docs/KNOWN_LIMITATIONS.md).

Second fictional case, records-heavy (98 files, about 2,000 passages; `python -m evaluations.run_records`): 11 of 13 planted items reported, 6 findings that were not planted (listed in
[`docs/PRODUCT_REVIEW_2026-12.md`](docs/PRODUCT_REVIEW_2026-12.md)), no false same-scene photo links. The checks were written after this case exposed their absence, so this is a regression baseline only.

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
