# Testing

```bash
pytest                         # backend: unit, integration, security, synthetic end-to-end (SQLite; ~6 min on 2 cores)
pytest -m "not slow"           # skip the 4-minute synthetic-case evaluation
NEXUS_TEST_DATABASE_URL=postgresql+psycopg2://nexus:nexus@127.0.0.1:5432/nexus_test pytest   # same suite on PostgreSQL
ruff check . && mypy
cd apps/web && npm run typecheck && npm run lint && npm test && npm run build

# browser end-to-end (real Chrome, real API + worker, nothing mocked)
scripts/e2e_stack.sh start && python scripts/make_e2e_fixtures.py
cd apps/web && npx playwright test; cd ../.. && scripts/e2e_stack.sh stop

python -m evaluations.run                          # scores the pipeline against the fictional ground truth
python -m evaluations.benchmarks.throughput --suite all
```

Tests use the real local engines (PP-OCRv3, YOLOX, Tesseract, Whisper ONNX, FFmpeg). Nothing is mocked except, in two
tests, the optional language model, which is replaced by a local HTTP stub that speaks the Ollama protocol so that a
*hostile* model can be simulated.

| Area | Where |
|---|---|
| Unit | `tests/unit` - security primitives, file sniffing, vault, temporal parsing, extraction, contradiction rules, statistics |
| API / integration | `tests/integration` - auth, evidence pipeline, intelligence, reasoning, media, enterprise, migrations |
| Authentication / authorization | `test_auth_api.py`, `tests/security/test_case_isolation.py` |
| Case isolation | `tests/security/test_case_isolation.py` (about 40 endpoints × 3 kinds of outsider) |
| Evidence integrity / chain of custody | `test_evidence_pipeline.py`, `tests/security/test_audit_integrity.py` |
| File upload security | `tests/security/test_upload_security.py` |
| Prompt injection | `tests/security/test_prompt_injection.py` |
| AI evaluation | `tests/e2e/test_synthetic_case.py`, `evaluations/run.py` |
| Backup and recovery | `test_enterprise.py::test_encrypted_vault_backup_tamper_detection_and_restore` |
| Database / migrations | `test_migrations.py`; whole suite on PostgreSQL |
| Frontend | `apps/web/lib/*.test.ts` (Vitest), `apps/web/e2e` (Playwright) |
| Load | `evaluations/benchmarks/throughput.py --suite concurrency` |
| Regression | CI (`.github/workflows/ci.yml`) runs all of the above except Playwright and the benchmarks |
