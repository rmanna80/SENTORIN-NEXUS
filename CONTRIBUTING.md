# Contributing

## Ground rules (these are product requirements, not style preferences)

1. **Evidence first.** Any factual output must carry a citation that `agents/verification_analyst.py` accepts. If it cannot, it is not shown.
2. **Facts and inferences stay separate.** Use the classification vocabulary in `nexus_core/models.py::CLASSIFICATIONS`.
3. **No analysis of people.** No biometric features, tracking, propensity or deception scoring, or arrest recommendations. Names of people that the evidence mentions are indexed (`NEXUS_PERSON_INDEX`, on by default) and never scored, ranked or profiled. Results describe records, never a person's conduct.
4. **Originals are immutable.** Only `nexus_core.storage.Vault` touches evidence bytes; every transformation is a derived artifact with a custody entry.
5. **Local by default.** No new outbound network call without an explicit, documented, disabled-by-default control.
6. **No fake functionality.** No hard-coded results, placeholder numbers or UI controls that do nothing. If something is not reliable, disable it and document why.
7. **Case isolation.** Every case-scoped query filters on `case_id`; every endpoint goes through `security.authorization.case_for`. Add the endpoint to `tests/security/test_case_isolation.py`.

## Workflow

* Branch from `main`; one logical change per pull request.
* `ruff check .`, `mypy`, `pytest`, and in `apps/web`: `npm run typecheck && npm run lint && npm test && npm run build` must pass.
* Schema changes need an Alembic migration (`alembic revision --autogenerate`), `python scripts/generate_erd.py`, and must pass `tests/integration/test_migrations.py`.
* Changes to an analysis engine must be accompanied by an evaluation run (`python -m evaluations.run`); commit the new `evaluations/results/latest.json`
  and say in the PR what moved and why.
* New dependencies: state licence, why an existing dependency does not suffice, and offline-install implications.
* Update `DEVELOPMENT_STATUS.md`, `docs/KNOWN_LIMITATIONS.md` and `CHANGELOG.md` when behaviour changes.
* Report only results you actually ran.
