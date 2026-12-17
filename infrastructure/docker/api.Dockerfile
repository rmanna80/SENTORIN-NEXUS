# syntax=docker/dockerfile:1
# API and worker image (same image, different command).
# Stage 1 compiles the Python packages that ship no ready-made wheel (pocketsphinx needs a C compiler and cmake).
# The compiler stays in this stage and is not part of the final image.
FROM python:3.12-slim-bookworm AS wheels
ENV PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends build-essential cmake swig && rm -rf /var/lib/apt/lists/*
WORKDIR /build
COPY pyproject.toml ./
RUN python - <<'PY' > requirements.txt
import tomllib
print("\n".join(tomllib.load(open("pyproject.toml", "rb"))["project"]["dependencies"]))
PY
RUN pip wheel --wheel-dir /wheels -r requirements.txt

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
# postgresql-client-16 comes from the PostgreSQL project's own repository: scripts/backup.py needs a pg_dump that is
# not older than the database server (postgres:16 in docker-compose.yml), and Debian bookworm ships version 15.
RUN apt-get update && apt-get install -y --no-install-recommends \
      tesseract-ocr tesseract-ocr-eng ffmpeg libgl1 libglib2.0-0 clamav ca-certificates curl \
    && install -d /usr/share/postgresql-common/pgdg \
    && curl -fsSL -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc https://www.postgresql.org/media/keys/ACCC4CF8.asc \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update && apt-get install -y --no-install-recommends postgresql-client-16 \
    && apt-get purge -y curl && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --from=wheels /build/requirements.txt ./requirements.txt
RUN --mount=type=bind,from=wheels,source=/wheels,target=/wheels pip install --no-index --find-links /wheels -r requirements.txt
COPY nexus_core ./nexus_core
COPY security ./security
COPY engines ./engines
COPY agents ./agents
COPY apps/__init__.py ./apps/__init__.py
COPY apps/api ./apps/api
COPY apps/worker ./apps/worker
COPY database ./database
COPY scripts ./scripts
COPY alembic.ini ./
# Model files are verified against a pinned SHA-256. Build with network access, or mount /app/models.
RUN python scripts/fetch_models.py || echo "model download skipped: mount models at /app/models"
RUN useradd --system --uid 10001 --home /app nexus && mkdir -p /data /backups /app/models && chown -R nexus /data /backups /app/models
USER nexus
# The root filesystem is read-only under docker-compose; anything that wants a cache or config directory gets /tmp.
ENV NEXUS_DATA_DIR=/data NEXUS_MODELS_DIR=/app/models NEXUS_ENV=production HOME=/tmp XDG_CACHE_HOME=/tmp/.cache MPLCONFIGDIR=/tmp/.mpl
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn apps.api.main:app --host 0.0.0.0 --port 8000 --proxy-headers"]
