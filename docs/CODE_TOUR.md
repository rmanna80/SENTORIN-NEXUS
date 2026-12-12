# How to read this codebase

About 9,400 lines of Python and a Next.js front end. You do not need to read it all. Follow **one file through the
system** and everything else falls into place.

## The mental model (read this first)

```
browser (apps/web)
   │  HTTPS + bearer token
   ▼
API (apps/api)  ──── checks who you are and whether you belong to the case (security/)
   │  writes rows + stores the file            │
   ▼                                           ▼
database (nexus_core/models.py)          vault (nexus_core/storage.py)
   ▲                                           ▲
   │  claims queued jobs                       │ reads originals, writes derived files
worker (apps/worker) ── runs agents/ ── which call engines/
```

Three layers, and the rule for which is which:

| Layer | Folder | Knows about | Does not know about |
|---|---|---|---|
| **Engines** | `engines/` | pixels, text, audio: pure functions (file in, facts out) | the database, users, cases |
| **Agents** | `agents/` | the database: load rows, call engines, save results | HTTP, the browser |
| **API** | `apps/api/routers/` | HTTP, permissions, audit logging | how any analysis works |

If you want to know *how something is detected*, look in `engines/`. If you want to know *when it runs and where it
is stored*, look in `agents/`. If you want to know *who may see it*, look in `security/` and the router.

## Reading order

Each step says what to look for. Budget about three hours for steps 1-6; that is enough to understand the system.

### 1. The data: `nexus_core/models.py` (20 min, skim)
Every table. Do not read line by line. Find these and read only them:
`Case`, `Evidence`, `DocumentPassage`, `Finding`, `Citation`, `AnalysisJob`, `CustodyEvent`.
Notice `CLASSIFICATIONS` at the top (the vocabulary that separates facts from inferences) and that almost
everything carries a `case_id`.

### 2. An upload, start to finish (45 min) - the most important path
1. `apps/api/routers/evidence.py` → the `upload` function: the HTTP entry point.
2. `security/uploads.py` → `validate_upload`: why the file's *content* is trusted, never its name.
3. `agents/coordinator.py` → `ingest`: hash, store the original once, write the first custody entry, queue a job.
4. `nexus_core/storage.py` → `Vault.put_original`: write-once storage and encryption.
5. `nexus_core/jobs.py` → `enqueue`, `claim`, `run_one`: the whole job queue is this one file.
6. `apps/worker/__main__.py`: a loop that calls `run_one`. That is all a worker is.
7. back to `agents/coordinator.py` → `process_evidence`: decides which analyst handles the file by its kind.

### 3. One analyst and its engine (30 min)
Pick documents, the easiest: `agents/document_analyst.py`, then `engines/documents/parse.py` and
`engines/documents/extract.py`. See how every passage is saved with a page number so it can be cited later.
Then, if you are curious about images: `agents/vision_analyst.py` → `engines/vision/ocr.py` and `detect.py`.

### 4. The comprehensive analysis (30 min)
`agents/orchestrator.py`. The `STEPS` list near the top **is** the analysis: ten steps, each a small function
further down the file. Read the list, then follow one step into its analyst:
* contradictions → `agents/anomaly_analyst.py::detect_contradictions` → `engines/reasoning/contradictions.py`
* source dependency → `agents/anomaly_analyst.py::source_groups` → `engines/reasoning/dependencies.py` (short, a good first engine to read)
* timeline → `agents/timeline_analyst.py` → `engines/timeline/temporal.py`

### 5. How a detection becomes a finding a person can trust (30 min) - the heart of the product
1. `agents/findings.py` → `generate_findings` and `upsert_finding`: every finding is built with citations,
   other explanations and a way to verify it. Note the block that refuses to overwrite a reviewer's decision.
2. `agents/verification_analyst.py` → `check_citation`: re-opens the source and checks the quote is really there.
   A finding without a valid citation is not stored.
3. `apps/api/routers/intel.py` → `review_finding`: the only way a finding becomes "verified" is a person.

### 6. Access control and the audit trail (30 min)
1. `security/authorization.py`: `ROLE_MATRIX` (what each role may do) and `case_for` (the one function every case
   route calls; it returns 404 if you are not a member).
2. `security/audit.py`: `audit`, `custody`, and how each row is chained to the previous one by hash.
3. `nexus_core/guards.py`: the database triggers that make those two tables append-only.

### 7. Then, as you need them
| You want to understand | Read |
|---|---|
| Search and the assistant | `engines/retrieval/search.py`, `agents/case_assistant.py` |
| Hypothesis review and the Skeptic | `agents/hypothesis_analyst.py` |
| The evidence graph | `agents/connection_analyst.py` |
| Reports | `agents/reporting_analyst.py`, `engines/reporting/render.py` |
| Sign-in, MFA, lockout | `security/authn.py`, `apps/api/routers/auth.py` |
| Case model, replay, what-if, hypothesis matrix | `agents/case_model.py` (one file, four functions), `tests/integration/test_case_model.py` |
| The quality metrics | `agents/quality_metrics.py`, `evaluations/run.py` (search for `scorecard`) |
| Audio / video | `agents/media_analyst.py`, `engines/audio/transcribe.py`, `engines/video/frames.py` |

### 8. The front end (optional, 30 min)
`apps/web/lib/api.ts` (every request goes through here) → `apps/web/components/Shell.tsx` (navigation) →
`apps/web/app/(app)/cases/[caseId]/page.tsx` (case overview) → `apps/web/components/Findings.tsx`.
Each folder under `apps/web/app/(app)/cases/[caseId]/` is one screen and matches one item in the left menu.

## Learn it by running it

Reading is half of it. These make the code concrete:

1. **Tests are the best documentation.** Read `tests/integration/test_evidence_pipeline.py` top to bottom: it uploads
   files and asserts what the system must do with them. Then `tests/security/test_case_isolation.py`.
2. **Run one test and watch.** `pytest tests/integration/test_quality_metrics.py -q`, then put a `breakpoint()` in
   `agents/coordinator.py::ingest` and run it again. Step through with `n` and `s`.
3. **Call an engine by hand.** Engines need no database:
   ```python
   from engines.reasoning import dependencies as D
   r = D.analyse([("p1", "docA", "The gate was locked when the night guard finished the last round."),
                  ("p2", "docB", "The gate was locked when the night guard finished the last round.")])
   print(r.groups, r.links)
   ```
4. **Load the demo case and click around** (`python scripts/load_demo.py`), with `docs/investigator_guide/guide.md` open.
5. **Change something small and see a test fail.** In `engines/reasoning/dependencies.py` set `STRONG_TOKENS = 30`
   and run `pytest tests/unit/test_dependencies.py`. Seeing which assertion breaks teaches what the constant does.

## Things that look odd but are deliberate

* **Case routes take `?case_id=` rather than `/cases/{id}/...`** for everything except the case record itself.
* **No ORM relationships between most tables.** Queries are explicit `select(...)` with a `case_id` filter so case
  isolation is visible on every line that reads data.
* **"Agents" are plain functions run in a fixed order.** Nothing decides on its own what to do next and nothing can
  call out of the process. The name describes responsibilities, not autonomy.
* **Engines return plain dataclasses and dicts** so they can be tested without a database.
* **Derived rows are deleted and rebuilt on re-analysis; findings never are.** A finding that no longer holds is
  marked superseded, so the history of what was once reported is kept.
* **Numbers called "score" are raw engine values.** There are no confidence percentages anywhere, on purpose.

Where things are decided, when you want to change behaviour: thresholds are constants at the top of each engine file;
permissions are in `ROLE_MATRIX`; settings are in `nexus_core/config.py` and `.env.example`.

## Added in 0.5.0: records, identifiers, e-mail

Read in this order:

1. `engines/records/tables.py` - `profile()` decides what each column is from its name; `run_checks()` runs the six row-level checks. Pure functions, no database.
2. `agents/records_analyst.py` - loads the tables stored on `DocumentPage.tables`, runs the checks, attaches the row passages as citations, and compares single-invoice documents with ledger rows.
3. `agents/anomaly_analyst.py` (search for "structured records") - where those results become `Anomaly` rows; `agents/findings.py` turns them into `record_pattern` findings through the usual verification gate.
4. `engines/documents/email.py` and its use in `agents/document_analyst.py` - each passage of an e-mail is labelled header, body or quoted.
5. `engines/documents/people.py` and `agents/entity_index.py` - pattern rules, then the index built on request.
6. `agents/timeline_analyst.py` (search for `record_entry` and `message_sent`).
7. Tests that show the behaviour end to end: `tests/integration/test_records_pipeline.py`.

## Added in 0.6.0: tasks, briefing, disclosure, PDF tables

1. `apps/api/routers/workflow.py` - all the new routes in one file. Start with `update_action` to see the "no closing without an outcome" rule.
2. `nexus_core/models.py::ActionItem` and `database/migrations/versions/0003_action_items.py`.
3. `agents/briefing.py` - one function; every section is a query, nothing is generated.
4. `agents/disclosure.py::build` - writes the zip, re-hashes each original, builds the manifest.
5. `engines/documents/parse.py::_layout_table` - how an unruled table is found: header line, white-space strips as column boundaries, carry-over to the next page. `agents/records_analyst.py::load_tables` joins the pages.
6. `tests/integration/test_workflow_and_pdf_tables.py` shows each behaviour end to end.
