# Changelog

## 0.9.6 - 2026-12-25

* **Interviews run with ARGUS.** NEXUS can receive an *interview record* from ARGUS, the Sentorin session console:
  when the interview happened, what was asked and answered, the consent recorded and the interviewer's notes. It
  arrives through the ordinary evidence upload, is shown on the evidence page as an Interview record, is read as a
  document, and appears once on the timeline (`interview_session`). A case can issue a **case reference** for ARGUS
  (number and ID only); a record made for another case is refused.
* **ARGUS measurements are refused at the door.** A record that carries any pulse, face or voice measurement field,
  a latency or a count is not stored. Such numbers cannot show whether someone is truthful and do not belong in a
  case file. A practice session is refused outside a synthetic case. Changed, unlabelled, imported or
  consent-incomplete records are kept and flagged for a person. See `docs/ARGUS_LINK.md`.
* New: `engines/records/interview_record.py`, `GET /cases/{id}/argus-reference`,
  `apps/web/components/InterviewRecord.tsx`, 5 integration tests on a record written by ARGUS 0.2.0. No schema change.
* In this development container 16 existing tests (speech, vision models, the generated demo case) cannot run for
  want of local models and tools; they fail the same way without this change. The other 180 pass.

## 0.9.5 - 2026-12-20

* **Unit Workspace.** One screen that lays the system out for a kind of investigation (thirteen of them: homicide,
  child abuse, financial crime, narcotics, cyber, property, missing persons, traffic, arson, internal affairs, cold
  case, prosecution, general). It lists the screens that matter in order, the sorts of evidence such cases usually
  hold with a count of what this case has, what is not built yet, and what the system will not do. Choosing a unit
  for the case is an ordinary audited case update (the existing `category` field; no schema change). Guidance only:
  it does not change what analysis runs or what anyone can see. New: `nexus_core/playbooks.py`, `agents/workspace.py`,
  `GET /workspace`. Written from published material; not reviewed by serving investigators.
* `docs/MARKET_REVIEW_2026-12.md`: what Cellebrite, Axon, Magnet, Flock, Peregrine, i2 and Nuix lead with, what NEXUS
  takes, what it deliberately does not, and the build order that follows (tags on items first).
* Timeline: a missing React key on row groups (console warning only).
## 0.9.4 - 2026-12-17

* **The case menu is five sections that open and close**: Case, Evidence, Analysis, Reasoning and Records. Only the
  section holding the current screen is open; it is marked even when closed, and opening a screen from search or a
  link opens its section. The 21 screens no longer sit in one long list that ran together. Workspace and
  Administration are unchanged. The list of screens is in `apps/web/lib/nav.ts`; the browser tests open sections
  through the same list (`e2e/nav.ts`) and check that closed sections hide their screens.

## 0.9.3 - 2026-12-17

* When the web app cannot reach the API it now says why. A failed request gives the browser no reason, so it asks
  the API's health check again without CORS: an answer means the API is running but does not accept the page's
  address (add it to `NEXUS_CORS_ORIGINS`); no answer means nothing listens at that address (is it running, and
  started with `--host 0.0.0.0` if the address is not localhost?).
* The API prints the page addresses it accepts when it starts, next to uvicorn's own lines.
* README: how to open NEXUS from another address than localhost, including WSL 2.

## 0.9.2 - 2026-12-17

* **Fixed: migration 0006 failed on SQLite on any installation with a case** ("FOREIGN KEY constraint failed"; every
  retry then failed with "table _alembic_tmp_users already exists", and the API would not start). It rebuilt the
  users table to widen one column and add another, and SQLite, with foreign keys on, refuses to drop a table that
  other rows refer to. Nothing was lost: the failed step changes nothing. It now adds the column in place and leaves
  the width alone on SQLite, which does not enforce VARCHAR lengths; PostgreSQL still widens it. A database left by
  the failed attempt (revision 0005 with `_alembic_tmp_users`) is repaired by the same migration. The earlier tests
  ran it only on databases without cases; two new tests run it with a case and on the left-behind state, and fail
  against the old migration.
* `alembic check` ignores VARCHAR length differences on SQLite, for the same reason.

## 0.9.1 - 2026-12-17

* **Fixed: after updating to 0.9.0 without running `alembic upgrade head`, the web app said "Cannot reach the NEXUS
  API".** The API was running. 0.9.0 adds a table and a column; a development start-up created the table directly but
  could not add the column, so every sign-in failed with a server error. That error reached the browser without CORS
  headers, which the browser reports as a network failure. Running the migration then failed too, because the table
  already existed. Now:
  * a development start-up upgrades a database Alembic manages before creating anything, and records the revision of
    a database it creates, so later updates apply in place (`nexus_core/schema.py`);
  * a production API refuses to start on a database behind the code and names the command to run; the worker waits
    for the schema instead of taking jobs against tables that are still changing;
  * migration 0005 accepts the table already being there (databases left in that state upgrade normally);
  * server errors are answered inside CORS, so the web app shows the error instead of "cannot reach";
  * the web app's message names the API address it tried.
* `scripts/load_demo.py` and `scripts/create_user.py` use the same start-up schema handling.

## 0.9.0 - 2026-12-17

Security core merged in from Panopticon (the owner's other investigative-platform project): two of the open security
issues in `DEVELOPMENT_STATUS.md` are closed and a third is narrowed. Also a second-source evaluation corpus, and the
two fixes it forced.

* **Signed audit checkpoints.** The worker signs the audit log's head and every chain of custody's head with an ECDSA
  P-256 key kept outside the database (`NEXUS_AUDIT_SIGNING_KEY`) every 5 minutes, and each backup signs one first.
  *Verify hash chain* now also checks every checkpoint: a chain rewritten consistently by someone with database access
  no longer passes. Checkpoints are append-only and linked; ones signed by an unknown key are refused; older keys are
  listed in `NEXUS_AUDIT_PREVIOUS_KEYS`. New: `security/checkpoints.py`, `scripts/audit_checkpoint.py`
  (`--verify`, `--export`), `scripts/generate_signing_key.py`, `GET /audit/checkpoints/latest`, migration 0005.
  `scripts/restore_drill.sh` now compares the restored copy with the live figures taken after the backup, since the
  backup itself adds a checkpoint (the first CI run of this version failed the drill on exactly that).
* **Envelope encryption at rest (NXV2), required in production.** Every object gets its own data key, wrapped by
  `NEXUS_VAULT_KEY`; content is encrypted in authenticated 1 MiB chunks bound to the object's name (reordering,
  truncation, extension and moving a file all fail); file names are an HMAC of the content hash, so the disk does not
  show which known files the vault holds. Reads and writes stream: memory no longer grows with file size (downloads
  and disclosure packages included). `scripts/vault_reencrypt.py` converts objects stored before a key was set or in
  the earlier NXV1 format, and changes the vault key by re-wrapping data keys only (`NEXUS_VAULT_PREVIOUS_KEYS`), with
  a custody entry per item. The API and worker refuse to start in production without the vault and signing keys.
* **Web sessions in an HttpOnly cookie.** The web app no longer holds the session token (it was in `sessionStorage`):
  the session is a `SameSite=Strict` HttpOnly cookie, every change carries a session-bound CSRF token kept in memory,
  and the session slides forward up to `NEXUS_SESSION_HOURS`. API clients keep bearer tokens. Cached data is dropped at
  sign-out and sign-in, so the next person at a shared workstation never sees the previous person's case. ADR-5 amended.
* **TOTP hardening.** Authenticator secrets are sealed under the vault key and bound to their user (migration 0006);
  each code is accepted once.
* **Dependency licence gate.** `license-policy.json` with `scripts/check_licenses.py` and `npm run licenses`, in CI.
  It flags **PyMuPDF (AGPL-3.0 or a commercial licence)**, recorded as an open decision for the owner.
* **A second-source evaluation corpus.** `datasets/synthetic/corpus` is Panopticon's multi-case generator (reports,
  statements, e-mail, CSV records, scanned pages, and a ground-truth file per case). It was written for that project,
  not with Nexus's detectors in view, though by the same tool, so it is not independent in the strict sense.
  `evaluations/run_corpus.py` loads it through the normal pipeline and scores the Identifier Index against the ground
  truth. **The first run listed 33 of 56 full names**; telephone numbers and e-mail addresses were all found. The misses
  had two causes, both fixed:
  * Names introduced by a role label (*Victim: ...*, *Suspect ...*, *Complainant*, *Driver*, *named by the victim
    as ...*) or in a qualified column (`registered_owner`) were not recognised. They are now.
  * **A CSV file with a title or `#` line above the header was parsed as garbage**: the delimiter was sniffed over the
    title, so every row was split on spaces. This also affected *Records & Ledgers* and *Messages & Contacts*. The table
    now starts at the first line with the file's usual field count; title and comment lines are kept as text.
  After the fixes: 56 of 56 full names, 51 of 52 listed names in the ground truth; a different seed (25 cases) 128 of
  128. Same templates throughout, so this is a regression baseline (`evaluations/results/corpus_latest.json`), not an
  accuracy figure. Evidence processed before this version keeps its old results: re-run `scripts/index_names.py` for
  the new name rules; CSV files with a title line need to be processed again.
* PostgreSQL sessions are pinned to UTC (a server left on local time returned timestamps with a local offset; two
  tests failed against such a server).
* Fixed in passing: the web app's session check left an unread response open, which kept the page from ever becoming
  network-idle. The TOTP tests failed now and then when a 30-second step ended mid-test; they now hold the clock.
  `evaluations/run_records.py` failed on a fresh checkout (it called `case_fraud.main()`, which never existed).
  *Messages & Contacts* listed who-contacts-whom tables in random order (by internal id); they now follow the evidence
  numbers, and the browser test no longer depends on which table comes first. `scripts/e2e_stack.sh stop` left the web
  server running; it now stops each process group.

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
