# Changelog

## 0.8.0 - 2026-12-17

Work driven by `docs/INVESTIGATOR_REVIEW.md`, which goes through the platform unit by unit.

* **Redacted copy for release.** A person enters the details that must not leave the case team (*Reports* screen).
  `GET /disclosure/package?redacted=true` then produces a copy in which each detail is replaced wherever it is found
  in text, removed from PDF pages (deleted, not covered), and redacted from file names and every record. Files that
  cannot be checked by reading (photographs, recordings, scans) are withheld and listed unless
  `include_unchecked=true`. Every produced file is read back; the package is refused if a detail is still readable.
  Originals and the complete package are unchanged. New: `engines/redaction`, `/redactions`, `/redactions/preview`,
  table `protected_details` (migration 0004). The audit log records that a detail was added, never the detail.
  Limits are listed in `docs/INVESTIGATOR_REVIEW.md`: exact details only, nothing inside pictures, fictional test data.
* **Messages & Contacts.** Message exports (a sender and a recipient column, or one party column plus a direction
  column, as phone-extraction tools produce) are read as conversations: grouped by chat number or by pair, put in time
  order, searchable, each message tied to its evidence item and row. A separate date and time-of-day column are
  combined; of several time columns the message's own is used; a "(UTC-5)" suffix is kept as written and not
  converted; a "Deleted" column is repeated as "marked deleted in the export". Call logs and message tables also get
  a who-contacts-whom table: per pair, the count, each direction, total seconds, first, last and busiest hour.
  New: `engines/records/conversations.py`, `agents/conversations.py`, `GET /conversations`, `/conversations/thread`.
  The two layouts were written from published descriptions of extraction-tool exports and tested on fictional files;
  **no real extraction report has been read by this code.**
* Browser test updated for names being listed by default (missed in 0.7.1: that release was pushed without the
  browser tests being run).

## 0.7.1 - 2026-12-17

* **Names of people are now listed in the Identifier Index by default** (`NEXUS_PERSON_INDEX=true`). This is the
  owner's decision on the question left open in `docs/PRODUCT_REVIEW_2026-12.md`; ADR-13 is amended again. What
  has not changed: names are an alphabetical index with citations. There is no score, rank, profile or cross-case
  lookup, and names are found by pattern, so an entry is a lead to check. Set the variable to `false` to leave names out.
* **`scripts/index_names.py`** adds names for evidence that was processed while the index was off. It reads the
  stored passage text only, skips what is already recorded, and writes an audit event per case.
* An installation whose `.env` still says `NEXUS_PERSON_INDEX=false` keeps names off until that line is changed.

## 0.7.0 - 2026-12-17

Production-readiness work. Summary of where that leaves the project: `docs/PRODUCTION_READINESS.md`.

* **Deployment is now tested.** `scripts/deploy_test.sh` builds the images and runs the compose stack end to end
  (health, hardening checks, smoke test, backup, restore drill, restart); CI runs it on every push. Its first run
  found that the API image had never been buildable and that backups could not run in the container; both fixed
  (wheel build stage; PostgreSQL 16 client). Added `.dockerignore`, a `/backups` volume, configurable ports and env file.
* **New operational scripts:** `scripts/verify_install.py` (schema version, audit and custody chains, every original
  re-hashed), `scripts/smoke_test.py` (17 steps over HTTP), `scripts/restore_drill.sh` (backup, verify, refuse a
  damaged copy, restore to a scratch database, compare).
* **Migration verified on a populated PostgreSQL database** (loaded at 0002 by the previous release, upgraded to 0003).
* **First tests on real public data** (`docs/REAL_DATA.md`, `scripts/fetch_public_data.py`, `evaluations/run_public.py`):
  a 159,243-row city ledger, 2,364 real e-mails, 11 PDFs with answer keys, 40 scanned receipts. Changes that followed:
  classification columns are not parties or accounts; the payee is chosen among name columns; standing charges are
  not "amounts below a limit"; internet-format mail parsed with the standard library; very large scans reduced
  before OCR (5.5 GB and 55 s down to under 2 GB); many similar anomalies reported once (946 findings on the real
  test case became 17); more date formats and amount headings; title rows skipped above ruled PDF tables.
* **Disclosure package is built on disk**, not in memory. Default size limit raised from 2 GB to 50 GB.
* **Accessibility:** automated axe-core scan of 12 screens in both themes added to the browser tests. Fixed muted-text
  contrast in both themes, three control names, a progress bar without a name and a wrongly nested tab list.
* Known and not fixed: all four contradictions reported on the real e-mail test case were false.


## 0.6.1 - 2026-12-12

* **Uploads continue in the background.** Files are handed to an upload manager (`apps/web/lib/uploads.ts`) that lives
  outside any screen, so moving to another screen or another case does not interrupt them. Progress shows at the top of
  every screen (`components/UploadTray.tsx`) and on the Evidence Vault. Files go five per request, so progress is real, a
  failed request loses only what was not yet sent, and the 200-files-per-request ceiling no longer limits one selection.
  Closing or reloading the browser tab still stops an upload; the browser asks first.
* Upload progress also shows in other browser tabs of the app (the tab that started the upload still does the sending).
* Fixed: on SQLite, an upload made while the worker was processing could fail with "database is locked" (HTTP 500). The
  file is now retried from its first byte.
* The API terminal now prints the reason for a 4xx answer (for example why an upload was refused).

## 0.6.0 - 2026-12-12

The four gaps listed at the end of `docs/PRODUCT_REVIEW_2026-12.md`.

* **Leads & Tasks** (`ActionItem`, migration `0003`, `GET/POST/PATCH /api/v1/actions`, new screen): leads to follow,
  records to obtain and checks to make, with owner and due date. Created only by people, here or from "Add a task for
  this finding". Cannot be closed without a written outcome; earlier values are kept in a history. Findings a reviewer
  marked inconclusive or partly verified that have no task are listed.
* **Disclosure package** (`agents/disclosure.py`, `GET /api/v1/disclosure/package`, panel on *Reports*): one zip with
  every original (re-hashed on the way out), a `sha256sum -c` manifest, the custody log with chain verification, and
  every finding whatever its review status. Nothing can be excluded. Each file's export is a custody event; the
  manifest hash is in the audit log. Size limit `NEXUS_DISCLOSURE_MAX_BYTES` (default 2 GB) with a records-only option.
* **Case Briefing** (`agents/briefing.py`, `GET /api/v1/briefing`, new screen): for someone joining a case. What to
  read first and why, unresolved conflicts, what is missing, what reviewers decided, theories, open tasks and
  questions, evidence nothing cites, recent changes. Assembled from records; no generated text.
* **Tables inside PDFs** (`engines/documents/parse.py`): ruled tables, and unruled statement-style tables recognised
  from column layout, are read as records, joined across pages, and go through the same record checks, with
  citations to the row on the page where it is printed. Table text is no longer duplicated into the page's prose.


## 0.5.0 - 2026-12-11

From a second, larger fictional case, a walk through the product as different investigators, and a review of
comparable products (`docs/PRODUCT_REVIEW_2026-12.md`).

* **Structured records** (`engines/records/tables.py`, `agents/records_analyst.py`): ledgers, call logs and message
  exports are read as tables. Cited findings in a new `record_pattern` category: amounts bunched just below a limit
  (round, or stated in a case document), an identifier recorded twice, one account or telephone number under two
  names, a record's creator approving its entries, calls repeatedly preceding entries, and a document whose total or
  date disagrees with the record. New *Records & Ledgers* screen and `GET /api/v1/records`.
* **Identifier Index** (`agents/entity_index.py`, `GET /api/v1/entities`): telephone numbers, e-mail addresses,
  accounts, organisations and reference numbers, each with every passage that mentions it and what is mentioned
  alongside. Names of people only with `NEXUS_PERSON_INDEX=true` (**off by default**; ADR-13 amended).
* **E-mail** (`engines/documents/email.py`): headers become metadata and one timeline entry; quoted replies are no
  longer compared as statements or counted as a second source.
* **Timeline**: table rows (`record_entry`) and e-mails (`message_sent`) are separate kinds with readable titles and
  create no "unaccounted gaps"; the screen has per-kind counts, a filter and paging.
* **Photographs**: areas where text was read are excluded from scene matching (identical captions or camera
  overlays no longer link unrelated photos).
* Fixed: a statistical outlier in a table was detected but then rejected by citation verification.
* Second evaluation: `python -m evaluations.run_records` (case generator `datasets/synthetic/case_fraud.py`).

## 0.4.0 - 2026-12-08

Interface redesign. No analysis behaviour changed.

* Light appearance by default with a dark switch; one colour system driven by theme variables.
* Menu grouped into Case, Evidence, Analysis, Reasoning and Records.
* A help strip on every screen: what it is for, what to take from it, how to use it, what it cannot tell you.
* Case overview shows four stages (add evidence, analyse, review, report), the next step, and what needs attention.
* Findings are collapsed until opened; the side panel stays closed until a source is opened.
* *Technical detail* switch hides fingerprints, method names and model versions unless wanted.
* Larger type and spacing; plainer wording in conflict findings.
* Fixed: `.env.example` value with a space was not quoted.

## 0.3.0 - 2026-12-07

* Case model (`agents/case_model.py`, *Case Model & Replay* screen): one structured view of the case; **replay** as of any
  moment; **change history** with who and why; **what-if** stress test (exclude an item, distrust its times).
* **Competing-hypothesis matrix** on Hypothesis Review: every theory against the same evidence, no totals or ranking.
* Timeline: day-only and hour-only times are stored and drawn as intervals.
* Reviews now record the previous classification and notes so a replay is exact.

## 0.2.0 - 2026-12-07

* Source-dependency detection (`engines/reasoning/dependencies.py`): word-for-word sentences, stated reliance and exact
  copies; reported as reviewable findings in a new `source_dependency` category.
* Ten-metric benchmark scorecard in the evaluation; live case quality metrics (`GET /api/v1/metrics`) and an
  *Analysis quality* panel on the case overview. Reviewer metrics show as unmeasured until people review findings.
* Synthetic case: planted dependency group and ground truth. `docs/BENCHMARK.md`, `docs/CODE_TOUR.md`, screenshots.
* Fixed a race in the browser test (identical input in the context panel).

## 0.1.0 - 2026-12-04 (prototype)

### Phase 0-1: foundation
Repository layout, configuration, 42-table schema with Alembic migrations (SQLite and PostgreSQL), authentication
(Argon2id, JWT, TOTP MFA, lockout, rate limits), role and case-membership authorization, evidence vault (SHA-256,
write-once originals, AES-256-GCM at rest, quarantine), hash-chained append-only audit and chain-of-custody logs,
durable job queue and worker, Next.js shell, CI workflow.

### Phase 2-5: analysis and workflow
Metadata, image, document, audio and video pipelines with local models; retrieval; timeline; knowledge graph;
anomaly and contradiction detection; cross-image comparison; findings with human review and revision history;
verification, hypothesis and skeptic analysts; cited case assistant; comprehensive-analysis orchestration;
reports (PDF, DOCX, CSV, JSON); image examination workspace; backup and restore; administration views.

### Phase 6: evaluation, hardening, documentation
Fictional "Lantern Quay" dataset (50 photographs, 20 reports, 10 statements, 5 videos, 5 audio files) with ground
truth and a one-command loader; evaluation framework; throughput benchmarks. Evaluation-driven fixes: spatial-spread
requirement for image matches, block-based PDF text, aggregated inventory anomalies, attachment reference handling,
error-level analysis demoted to a visualisation, stale findings superseded. Per-case search index cache;
quadratic timeline cross-reference removed (found by the 10,000-document benchmark).
Next.js 16.5 and Vitest 5 (clears all `npm audit` advisories). Documentation set.
