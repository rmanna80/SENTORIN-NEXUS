# API and worker image (same image, different command).
FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends \
      tesseract-ocr tesseract-ocr-eng ffmpeg libgl1 libglib2.0-0 clamav \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml ./
RUN python - <<'PY' > requirements.txt
import tomllib
print("\n".join(tomllib.load(open("pyproject.toml", "rb"))["project"]["dependencies"]))
PY
RUN pip install -r requirements.txt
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
RUN useradd --system --uid 10001 --home /app nexus && mkdir -p /data && chown -R nexus /data /app/models
USER nexus
ENV NEXUS_DATA_DIR=/data NEXUS_MODELS_DIR=/app/models NEXUS_ENV=production
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn apps.api.main:app --host 0.0.0.0 --port 8000 --proxy-headers"]
