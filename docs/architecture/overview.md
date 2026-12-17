# SENTORIN NEXUS — System architecture

## 1. Shape of the system

A **modular monolith** (one API process, one codebase) with **independently scalable
background workers**. The 23 logical services in the product specification are modules
with explicit interfaces, not network services. They can be split out later along the
same seams without changing callers.

```mermaid
flowchart LR
  subgraph Browser
    UI[Investigator web app<br/>Next.js / React / TypeScript]
  end
  subgraph Host["Workstation or department server (no outbound network needed)"]
    API[API - FastAPI<br/>authn/authz, case mgmt, vault API,<br/>search, assistant, reports, audit]
    W1[Worker 1..N<br/>python -m apps.worker]
    DB[(PostgreSQL<br/>or SQLite in dev)]
    V[(Evidence vault<br/>content-addressed, write-once,<br/>AES-256-GCM at rest)]
    M[/Local models<br/>YOLOX · PP-OCRv3 · Tesseract ·<br/>speech-to-text · optional local LLM/]
  end
  UI -- HTTPS, HttpOnly session cookie + CSRF header --> API
  API <--> DB
  API <--> V
  W1 <--> DB
  W1 <--> V
  W1 --> M
  API --> M
```

| Spec service | Where it lives |
|---|---|
| Investigator web application | `apps/web` |
| Authentication and authorization | `security/authn.py`, `security/authorization.py`, `apps/api/routers/auth.py` |
| Case management | `apps/api/routers/cases.py` |
| Digital evidence vault | `nexus_core/storage.py`, `apps/api/routers/evidence.py` |
| Evidence ingestion pipeline | `agents/coordinator.py`, `security/uploads.py` |
| Computer vision engine | `engines/vision/*`, `agents/vision_analyst.py` |
| Document intelligence engine | `engines/documents/*`, `agents/document_analyst.py` |
| Audio / video intelligence engines | `engines/audio/*`, `engines/video/*`, `agents/media_analyst.py` |
| Metadata extraction engine | `engines/metadata/*` |
| Evidence knowledge graph | `agents/connection_analyst.py` (NetworkX; rows in `graph_nodes`/`graph_edges`) |
| Timeline reconstruction engine | `engines/timeline/temporal.py`, `agents/timeline_analyst.py` |
| Statistical anomaly detection | `engines/anomalies/stats.py`, `agents/anomaly_analyst.py` |
| Cross-evidence correlation | `agents/vision_analyst.py::cross_image_analysis`, `agents/connection_analyst.py` |
| Hypothesis analysis engine | `agents/hypothesis_analyst.py` (Hypothesis + Skeptic analysts) |
| Evidence verification engine | `agents/verification_analyst.py` |
| AI orchestration service | `agents/orchestrator.py` |
| Semantic search engine | `engines/retrieval/search.py` |
| Reporting engine | `agents/reporting_analyst.py`, `engines/reporting/render.py` |
| Audit and compliance service | `security/audit.py`, `nexus_core/guards.py` |
| Model management service | `apps/api/routers/admin.py::model_inventory`, `model_executions` table |
| Background processing service | `nexus_core/jobs.py`, `apps/worker` |
| System administration console | `apps/web/app/(app)/admin`, `/team`, `/audit` |

## 2. Request and processing flow

1. **Upload** (`POST /evidence/upload`): the stream is spooled to a private temp file while
   SHA-256 is computed → content-based type identification → structural/bomb checks →
   optional malware scan → the original is written once to the vault (or quarantined) →
   evidence row, hash row, chain-of-custody entries, audit entry → a `process_evidence` job is queued.
2. **Worker** claims the job (atomic compare-and-set), re-verifies the stored original against
   its recorded hash, runs the pipeline for the evidence kind, records every model invocation
   (`model_executions`) and every derived artifact (custody `derived_artifact`), and sets the
   investigator-facing state (`completed`, `requires_review`, `failed`).
3. **Comprehensive analysis** (`POST /analysis/comprehensive`) creates a parent job and ten
   chained step jobs: inventory → provenance → cross-image → timeline → contradictions →
   anomalies → hypotheses (+skeptic) → graph → findings (after citation verification) → finalize.
   UI progress is the count of finished step jobs.
4. **Questions** (`POST /chat`): routed to structured records where the system already knows
   the answer, otherwise hybrid retrieval scoped to the case; every statement carries citations
   that were re-validated at answer time; insufficient coverage yields an explicit abstention.

## 3. Architecture decisions

| # | Decision | Why | Trade-off / revisit when |
|---|---|---|---|
| ADR-1 | Modular monolith + DB-backed workers | Smallest operable footprint for a workstation or air-gapped server; one transaction boundary for evidence + custody + audit | Split engines into services when GPU scheduling across hosts is needed |
| ADR-2 | Durable job queue in the database instead of Celery/Redis | Job state *is* audit data and *is* the progress indicator; survives restarts; one less daemon offline | Polling latency (~1 s). Move to a broker at very high job rates |
| ADR-3 | PostgreSQL in deployment, SQLite for development/tests; portable column types | Tests and demos run with zero setup; the full suite also runs against PostgreSQL in CI | pgvector is **not** used yet (ADR-6) |
| ADR-4 | Content-addressed, write-once originals; derived artifacts stored separately | Originals can never be overwritten by construction; exact duplicates are detected for free | Deletion requires an explicit, audited procedure (not implemented in the UI) |
| ADR-5 | **Amended in 0.9.0 (from Panopticon):** the web app's session is an HttpOnly, SameSite=Strict cookie with a session-bound CSRF token on every change; API clients and scripts keep the bearer header. Was: bearer token in memory + sessionStorage | An injected script can no longer copy the session token out of the browser | CSRF protection is now required for cookie requests (enforced in `apps/api/deps.py`, tested) |
| ADR-6 | Per-case in-process vector search over float32 blobs | Case isolation is structural (every search loads one case); cases are small enough for exact search | Add pgvector/HNSW when a single case exceeds ~200k passages |
| ADR-7 | Deterministic engines first; a language model is optional and never required | Reproducible, testable, no fabricated text, runs on CPU; satisfies "do not use an LLM where an algorithm is more reliable" | Paraphrase-level understanding needs a neural model (see known limitations) |
| ADR-8 | YOLOX-tiny (Apache-2.0) via ONNX Runtime instead of Ultralytics YOLO (AGPL-3.0) | Licence compatible with a proprietary product; no PyTorch dependency; CPU-capable | 80 COCO classes only; evaluate larger/forensic-specific detectors |
| ADR-9 | PP-OCRv3 for photographs, Tesseract for scanned pages | Measured: Tesseract missed small scene text that PP-OCRv3 read (see evaluations) | PP-OCR models are multilingual-CJK/Latin; other scripts need other weights |
| ADR-10 | Server-side page rasterisation instead of shipping PDFs to PDF.js | The browser never parses untrusted evidence files; active content cannot reach it | No in-browser text selection on the page image (extracted text view provides it) |
| ADR-11 | Offline coordinate plot instead of MapLibre | No tile server ships with the product and the UI must not call the internet | Add MapLibre when a locally hosted tile set is part of the deployment |
| ADR-12 | Hash-chained audit/custody logs + DB triggers; no blockchain | Tamper evidence with one SQL table; verifiable offline | Head hash should be exported to external WORM storage |
| ADR-13 | No biometric features, no tracking, no scoring of people. Names of people that the evidence mentions are listed alphabetically with citations and nothing else; a deployment can leave them out with `NEXUS_PERSON_INDEX=false` (amended in 0.5.0 as an opt-in, made the default in 0.7.1 by the owner's decision; see `docs/PRODUCT_REVIEW_2026-12.md`) | Product principle: analyse evidence, not people | An index of names is a step towards organising by person; it stays an index (no score, rank or profile) and can be switched off |

Frameworks from the suggested stack that were **not** added, and why: Redis/Celery (ADR-2),
pgvector (ADR-6), Neo4j (NetworkX is sufficient at case scale), Keycloak/OIDC (local accounts
with Argon2id + TOTP are implemented; OIDC is on the roadmap), MinIO (filesystem backend behind
the same interface), PyTorch/Transformers/CLIP/SAM (no model that needs them is integrated yet),
shadcn/ui, Recharts, MapLibre, PDF.js (ADR-10/11), Prometheus/Grafana/OpenTelemetry (health and
status endpoints exist; a metrics exporter is on the roadmap).

## 4. Data classification vocabulary

Every observation, event, finding and assistant statement carries one of:
`verified_observation`, `reported_statement`, `extracted_metadata`, `computed_result`,
`possible_connection`, `ai_hypothesis`, `contradicted_claim`, `unknown`, `investigator_verified`.
Only an investigator's review can produce `investigator_verified`.

## 5. Interfaces between modules

* Engines (`engines/*`) are pure functions over bytes/text/arrays. They never touch the database.
* Agents (`agents/*`) own database writes for their domain and call engines.
* Routers (`apps/api/routers/*`) authenticate, authorize (`security.authorization.case_for`),
  validate input, call agents, and write audit entries. They contain no analysis logic.
* The vault (`nexus_core.storage.Vault`) is the only code that reads or writes evidence bytes.
* Jobs (`nexus_core.jobs`) are the only way long work is scheduled.
