# Changelog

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
