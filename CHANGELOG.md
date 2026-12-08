# Changelog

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
