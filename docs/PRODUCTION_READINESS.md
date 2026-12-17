# Production readiness

Where the project stands against what a department would need before putting real evidence in it. Updated
2026-12-17 for version 0.7.0. "Verified" means executed, with the command given so it can be repeated.

**It is still not production-ready.** The engineering gates below are closed; the ones that need people other than
the developer are not, and they are the ones that matter most.

## Closed in 0.7.0 (verified)

| Gate | How it was verified | Repeat it |
|---|---|---|
| Runs on PostgreSQL 16 in production mode (real secret key, encrypted vault) | 17-step smoke test over HTTP against a running API and worker | `scripts/smoke_test.py --url ... --email ... --password ...` |
| Schema migration on a database that holds data | Demo case (90 files, 3,342 rows) loaded with the previous release's code at schema 0002, upgraded to 0003; every row count, original hash, audit and custody chain compared before and after | `scripts/verify_install.py --json` before and after `alembic upgrade head` |
| Backup can be restored, and the restored copy works | Encrypted backup, a deliberately damaged copy refused, restore to an empty database and folder, integrity compared, then the smoke test run against the restored copy | `scripts/restore_drill.sh <empty-database-url>` |
| Docker images build; the compose deployment works | On GitHub's build machines on every push: build, start, health, non-root user, read-only file system, worker has no internet route, smoke test (including a photograph through OCR), backup and restore drill inside the containers, full stop and start with data intact | `scripts/deploy_test.sh` (needs Docker); CI job `docker` |
| Tests run in CI | They had not been running: the workflow stopped at the dependency audit on every commit until 2026-12-17 | GitHub Actions, workflow `ci` |
| Dependency audit | `npm audit`: 0 known vulnerabilities. `pip-audit --strict` passes in CI | CI job `backend`, `web` |
| Disclosure package not limited by memory | Built in a file beside the vault; limit configurable (default 50 GB) and checked against free disk space | — |
| Automated accessibility scan | axe-core, WCAG 2.0/2.1 A and AA rules, 12 screens in light and dark: no serious or critical violations after fixing contrast, labels and one role error | `npx playwright test e2e/a11y.spec.ts` |
| First tests on real public data | See `docs/REAL_DATA.md` | `python -m evaluations.run_public` |

Two defects the deployment test found on its first run, both now fixed: the image could not be built at all (a
package needed a compiler the image lacked), and backups could not have run inside the container (no `pg_dump`).

## Open: needs you

| Gate | What is needed |
|---|---|
| A real deployment target | Nothing has been deployed anywhere that persists. Decide where the first installation lives (a department server, your own machine, a private cloud). This product is designed to run on premises; a public cloud changes the security picture and is your decision |
| TLS | `infrastructure/deployment/Caddyfile` exists and has never been exercised. It needs a host name and certificate |
| Secrets and key custody | Who holds `NEXUS_VAULT_KEY`, where its copy is kept, and what happens if it is lost (the evidence is unrecoverable) |
| Backup schedule and off-site copy | The tools exist; nothing runs them on a schedule or copies the result off the machine |
| Malware signatures | ClamAV is in the image without a signature database. It needs `freshclam` (internet) or signatures brought in by hand; until then uploads are accepted with a warning, not scanned |
| Names of people in the index | Decided 2026-12-17: on by default (`NEXUS_PERSON_INDEX=true`). Pattern-based, so entries are leads to check |
| More real data | Datasets from Kaggle or elsewhere that could not be reached from the development environment |

## Open: needs other people

| Gate | Why it cannot be done here |
|---|---|
| A pilot on real cases with real investigators | The only way to learn whether findings are right, useful and not misleading. Needs a department, a data-sharing agreement and people's time |
| Independent penetration test | A security review by the people who wrote the code is not independent. None has been done |
| CJIS Security Policy assessment (US law-enforcement data) | Nothing in this repository makes a deployment compliant and no compliance is claimed. An agency's CJIS Systems Officer assesses the deployed system: personnel screening, facility controls, advanced authentication, encryption modules (FIPS-validated cryptography is **not** used here), audit retention, incident response |
| Legal review | Evidence handling, retention, disclosure format and admissibility differ by jurisdiction |
| Screen-reader and keyboard testing by a person | The automated scan covers only what a machine can check |

## Open: engineering still to do

| Item | State |
|---|---|
| Contradiction detection on real e-mail | 4 of 4 reported on the real test case were wrong (tables of numbers read as conflicting statements) |
| OCR speed | About 12 s per receipt on 2 CPU cores. No GPU path has ever been run |
| Tables without a header row, non-English headings, European number format | Not read (see `docs/REAL_DATA.md`) |
| Scale | Largest full case run: 98 files. Largest ledger through the checks: 159,243 rows (engine only, not through upload and analysis). The 10,000-document benchmark predates the records features |
| High availability, monitoring, alerting, log shipping | None. Single host, logs to standard output |
| Upgrade path | One migration tested on one populated database |
| Redaction | Built in 0.8.0 for the disclosure package (exact details, text and PDF; pictures, recordings and scans are withheld). Tested on fictional files only; not reviewed against any jurisdiction's disclosure rules |
| Statement compared with records; scanned tables; mailbox formats (.pst, .mbox); a real language model | Not built or never run |
| Browsers other than Chrome | Not tested |
