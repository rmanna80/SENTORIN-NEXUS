# Installation and operation

Two supported ways to run NEXUS. Both keep every byte of evidence on the machine(s) you run it on.

| | Local processes (workstation / development) | Docker Compose (department server) |
|---|---|---|
| Verified in the development sandbox | **Yes** - every command below was run | **No** - written, not built or run (no Docker daemon was available) |
| Database | SQLite file (default) or PostgreSQL | PostgreSQL 16 |

## 1. Local processes

Requirements: Linux, Python 3.11+, Node.js 20.9+, `tesseract-ocr`, `ffmpeg`. Optional: `clamav` (malware scanning), `espeak-ng` (only to *generate* the demo audio).

```bash
git clone https://github.com/rmanna80/SENTORIN-NEXUS.git && cd SENTORIN-NEXUS
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"

# Local models (the only step that needs the internet; ~120 MB; SHA-256 pinned and verified)
python scripts/fetch_models.py

cp .env.example .env            # then edit: set NEXUS_SECRET_KEY, NEXUS_VAULT_KEY and NEXUS_AUDIT_SIGNING_KEY (all required in production)
python scripts/generate_vault_key.py     # prints a key for NEXUS_VAULT_KEY - back it up separately from the data
python scripts/generate_signing_key.py   # prints a key for NEXUS_AUDIT_SIGNING_KEY - keep it out of the database and its backups
set -a && . ./.env && set +a

alembic upgrade head                                   # create / upgrade the schema
python scripts/create_user.py admin@dept.example "Admin Name" admin --org "My Department"
python scripts/create_user.py inv@dept.example "Investigator Name" investigator --org "My Department"

uvicorn apps.api.main:app --host 127.0.0.1 --port 8000   # terminal 1: API (docs at /api/docs)
python -m apps.worker                                    # terminal 2: background worker (start more for throughput)
cd apps/web && npm ci && npm run build && npm start      # terminal 3: web UI on http://localhost:3000
```

In `NEXUS_ENV=development` the API also creates tables on start, so `alembic upgrade head` is optional there.
In production the API refuses to start without `NEXUS_SECRET_KEY` and only Alembic manages the schema.

### Fictional demonstration case (one command)

```bash
python scripts/load_demo.py
```

Generates 90 entirely fictional evidence files (50 photographs, 20 reports, 10 statements, 5 videos, 5 recordings),
loads them into a new case, processes them with the local models and runs the comprehensive analysis. It prints the
demo sign-in once. Measured in the sandbox (2 CPU cores, no GPU): about 4 minutes. Needs `espeak-ng` to synthesise the audio.

## 2. Docker Compose

```bash
cp .env.example .env     # set NEXUS_SECRET_KEY, NEXUS_VAULT_KEY, NEXUS_AUDIT_SIGNING_KEY, POSTGRES_PASSWORD, NEXUS_BOOTSTRAP_ADMIN_*
docker compose build     # needs internet once (base images, packages, model download)
docker compose up -d
```

* `api`, `worker` (2 replicas) and `db` sit on an **internal network with no route to the internet**.
* Ports are bound to `127.0.0.1`. Put the TLS reverse proxy in `infrastructure/deployment/Caddyfile` in front before exposing the service.
* The first administrator is created from `NEXUS_BOOTSTRAP_ADMIN_EMAIL` / `NEXUS_BOOTSTRAP_ADMIN_PASSWORD` when the user table is empty.

### Offline / air-gapped installation

1. On a connected machine: `docker compose build`, then `docker save sentorin-nexus-api sentorin-nexus-web postgres:16-bookworm | gzip > nexus-images.tar.gz`.
2. Transfer the archive; on the target: `docker load < nexus-images.tar.gz`, then `docker compose up -d --no-build`.
3. Model files are inside the API image. If you build without network, place `yolox_tiny.onnx` and `whisper-tiny.en/` in a volume
   mounted at `/app/models`; the application verifies their pinned SHA-256 before loading them.
4. Without Docker: `pip download -d wheels ".[dev]"` on a connected machine of the same OS/Python, then `pip install --no-index --find-links wheels -e .`.

The application itself makes no outbound connections. The optional local language model client refuses any address that is not loopback or private.

## 3. Backup and recovery

```bash
python scripts/backup.py create  /backups/nexus-$(date +%F).nxb
python scripts/backup.py verify  /backups/nexus-2026-03-15.nxb
python scripts/backup.py restore /backups/nexus-2026-03-15.nxb --data-dir /srv/nexus-restored [--database-url postgresql+psycopg2://...]
```

The archive holds the database dump, every vault object and a manifest with SHA-256 for each member and the audit-chain head.
With `NEXUS_VAULT_KEY` set the whole archive is encrypted and authenticated; without it the tool warns that the backup is in the clear.
Restore refuses to overwrite a non-empty directory. After a restore run **Verify integrity** on a sample of evidence and **Verify hash chain** under Audit Logs.
Automated tests cover create → tamper / truncate / wrong key → restore → integrity verification on SQLite; the PostgreSQL path (`pg_dump` / `psql`) was run by hand.

## 4. Deployment profiles

| Profile | How | Notes |
|---|---|---|
| Development workstation | local processes, SQLite, CPU | everything works on CPU; this is what the sandbox measurements describe |
| Investigator workstation | local processes or Compose; `pip install onnxruntime-gpu` for NVIDIA | ONNX Runtime uses CUDA automatically when available (not tested: no GPU in the sandbox) |
| Department server | Compose, PostgreSQL, several `worker` replicas, reverse proxy with TLS | add workers with `docker compose up -d --scale worker=N` |
| Enterprise | not provided | high availability, distributed inference and centralised model distribution are roadmap items |

## 5. Upgrades

`git pull`, `pip install -e .`, `alembic upgrade head`, restart API and workers, rebuild the web app (`npm ci && npm run build`). Take a backup first.

A production API or worker will not start on a database behind the code: the API stops with the revision it found and the one it
needs, and the worker waits. Docker Compose runs the migrations itself before the API starts. In development the API upgrades the
database when it starts (and logs that it did), so a forgotten `alembic upgrade head` no longer breaks sign-in; the web app still
has to be rebuilt to pick up its own changes.

## 6. Running the tests

See `docs/deployment/testing.md`.

## Checking an installation (added in 0.7.0)

| When | Command | What it tells you |
|---|---|---|
| Before trusting the Docker files on a new machine | `scripts/deploy_test.sh` | Builds the images and runs a throwaway copy of the whole stack (own ports, own volumes, own secrets): health, hardening, smoke test, backup, restore drill, restart. Removes everything it made |
| After installing or upgrading | `docker compose exec api python scripts/verify_install.py` | Schema is at the newest version, audit and custody chains verify, every original still matches its recorded hash |
| After installing or upgrading | `docker compose exec api python scripts/smoke_test.py --email you@dept.example --password '...'` | A real user can sign in, upload, get a file processed, search, add a task, read the briefing and download a disclosure package. Leaves one archived case named SMOKE-... |
| After installing, then on a schedule | `docker compose exec db createdb -U nexus nexus_drill` then `docker compose exec api sh -c 'scripts/restore_drill.sh "$(echo $NEXUS_DATABASE_URL | sed s#/nexus\$#/nexus_drill#)"'` | A backup of this installation can be restored and the restored copy is intact. Drop the `nexus_drill` database afterwards |

Backups made with `docker compose exec api python scripts/backup.py create /backups/<name>.nxb` land on the
`backups` volume. That volume is on the same machine as the evidence: copy the file somewhere else.

Upgrading a Docker installation: take a backup, `git pull`, `docker compose build`, `docker compose up -d`. The API
container applies database migrations when it starts.
