"""Central configuration. Every value comes from the environment (see .env.example).

Defaults are chosen for a local, offline, single-workstation development profile.
External AI APIs do not exist in this codebase; the only optional network model
endpoint is a *local* Ollama server, which is disabled unless NEXUS_LLM_PROVIDER=ollama
and whose URL must resolve to a loopback/private address (enforced in engines.reasoning.llm).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


def _bool(name: str, default: bool) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    env: str = field(default_factory=lambda: _env("NEXUS_ENV", "development"))
    data_dir: Path = field(default_factory=lambda: Path(_env("NEXUS_DATA_DIR", str(REPO_ROOT / "data"))))
    database_url: str = field(default_factory=lambda: _env("NEXUS_DATABASE_URL", ""))
    secret_key: str = field(default_factory=lambda: _env("NEXUS_SECRET_KEY", ""))
    # 32-byte key, base64. Required in production. Every new vault object is written in the NXV2 envelope format
    # (its own data key, wrapped by this key). Earlier keys, comma-separated, only decrypt (after a key change).
    vault_key_b64: str = field(default_factory=lambda: _env("NEXUS_VAULT_KEY", ""))
    vault_previous_keys: str = field(default_factory=lambda: _env("NEXUS_VAULT_PREVIOUS_KEYS", ""))
    # ECDSA P-256 private key (PKCS#8 DER, base64; scripts/generate_signing_key.py) that signs audit checkpoints.
    # Keep it out of the database and its backups. Unset: no checkpoints are written and verification says so.
    audit_signing_key_b64: str = field(default_factory=lambda: _env("NEXUS_AUDIT_SIGNING_KEY", ""))
    audit_previous_keys: str = field(default_factory=lambda: _env("NEXUS_AUDIT_PREVIOUS_KEYS", ""))
    checkpoint_minutes: int = field(default_factory=lambda: _int("NEXUS_CHECKPOINT_MINUTES", 5))
    access_token_minutes: int = field(default_factory=lambda: _int("NEXUS_ACCESS_TOKEN_MINUTES", 30))
    session_hours: int = field(default_factory=lambda: _int("NEXUS_SESSION_HOURS", 12))
    lockout_threshold: int = field(default_factory=lambda: _int("NEXUS_LOCKOUT_THRESHOLD", 5))
    lockout_minutes: int = field(default_factory=lambda: _int("NEXUS_LOCKOUT_MINUTES", 15))
    max_upload_mb: int = field(default_factory=lambda: _int("NEXUS_MAX_UPLOAD_MB", 2048))
    max_image_pixels: int = field(default_factory=lambda: _int("NEXUS_MAX_IMAGE_PIXELS", 120_000_000))
    max_archive_ratio: int = field(default_factory=lambda: _int("NEXUS_MAX_ARCHIVE_RATIO", 200))
    max_archive_uncompressed_mb: int = field(default_factory=lambda: _int("NEXUS_MAX_ARCHIVE_UNCOMPRESSED_MB", 1024))
    max_pdf_pages: int = field(default_factory=lambda: _int("NEXUS_MAX_PDF_PAGES", 5000))
    max_video_frames: int = field(default_factory=lambda: _int("NEXUS_MAX_VIDEO_FRAMES", 400))
    rate_limit_per_minute: int = field(default_factory=lambda: _int("NEXUS_RATE_LIMIT_PER_MINUTE", 600))
    login_rate_limit_per_minute: int = field(default_factory=lambda: _int("NEXUS_LOGIN_RATE_LIMIT_PER_MINUTE", 20))
    cors_origins: str = field(default_factory=lambda: _env("NEXUS_CORS_ORIGINS", "http://localhost:3000"))
    models_dir: Path = field(default_factory=lambda: Path(_env("NEXUS_MODELS_DIR", str(REPO_ROOT / "models"))))
    # --- local AI providers -------------------------------------------------
    llm_provider: str = field(default_factory=lambda: _env("NEXUS_LLM_PROVIDER", "none"))  # none | ollama
    ollama_url: str = field(default_factory=lambda: _env("NEXUS_OLLAMA_URL", "http://127.0.0.1:11434"))
    ollama_model: str = field(default_factory=lambda: _env("NEXUS_OLLAMA_MODEL", ""))
    stt_provider: str = field(default_factory=lambda: _env("NEXUS_STT_PROVIDER", "auto"))  # auto|faster-whisper|pocketsphinx|none
    whisper_model_path: str = field(default_factory=lambda: _env("NEXUS_WHISPER_MODEL_PATH", ""))
    ocr_lang: str = field(default_factory=lambda: _env("NEXUS_OCR_LANG", "eng"))
    malware_scanner: str = field(default_factory=lambda: _env("NEXUS_MALWARE_SCANNER", "auto"))  # auto|clamav|none
    require_malware_scan: bool = field(default_factory=lambda: _bool("NEXUS_REQUIRE_MALWARE_SCAN", False))
    worker_poll_seconds: float = field(default_factory=lambda: float(_env("NEXUS_WORKER_POLL_SECONDS", "1.0")))
    job_max_attempts: int = field(default_factory=lambda: _int("NEXUS_JOB_MAX_ATTEMPTS", 3))
    job_timeout_seconds: int = field(default_factory=lambda: _int("NEXUS_JOB_TIMEOUT_SECONDS", 3600))
    default_timezone: str = field(default_factory=lambda: _env("NEXUS_DEFAULT_TIMEZONE", "UTC"))
    disclosure_max_bytes: int = field(default_factory=lambda: int(_env("NEXUS_DISCLOSURE_MAX_BYTES", str(50 * 1024**3))))
    # On by default since 0.7.1 (owner's decision; ADR-13 amended). Names of people that the evidence itself mentions
    # are listed in the identifier index with their citations. No scoring or ranking either way. Set to false to
    # leave names out.
    person_index: bool = field(default_factory=lambda: _bool("NEXUS_PERSON_INDEX", True))

    def production_problems(self) -> list[str]:
        """Settings a production deployment must have; the API and worker refuse to start without them."""
        if self.env != "production":
            return []
        problems = []
        if not self.secret_key:
            problems.append("NEXUS_SECRET_KEY is not set")
        if not self.vault_key_b64:
            problems.append("NEXUS_VAULT_KEY is not set: evidence would be stored unencrypted (scripts/generate_vault_key.py)")
        if not self.audit_signing_key_b64:
            problems.append("NEXUS_AUDIT_SIGNING_KEY is not set: the audit log would not be signed (scripts/generate_signing_key.py)")
        return problems

    @property
    def db_url(self) -> str:
        if self.database_url:
            return self.database_url
        self.data_dir.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{self.data_dir / 'nexus.db'}"

    @property
    def vault_dir(self) -> Path:
        return self.data_dir / "vault"

    @property
    def jwt_secret(self) -> str:
        if self.secret_key:
            return self.secret_key
        if self.env == "production":
            raise RuntimeError("NEXUS_SECRET_KEY must be set in production")
        # Development only: persist a random secret so tokens survive restarts.
        p = self.data_dir / ".dev_secret"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if not p.exists():
            p.write_text(os.urandom(48).hex())
            p.chmod(0o600)
        return p.read_text().strip()


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings() -> None:
    get_settings.cache_clear()
