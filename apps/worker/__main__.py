"""Background processing worker. Run: python -m apps.worker  (any number of processes)."""
from __future__ import annotations

import logging
import os
import signal
import socket
import time

import agents.coordinator  # noqa: F401  (registers job handlers)
import agents.orchestrator  # noqa: F401
from nexus_core import jobs
from nexus_core.config import get_settings
from nexus_core.db import session_scope
from security.checkpoints import maybe_checkpoint

log = logging.getLogger("nexus.worker")
_stop = False


def _handle(signum, frame):  # pragma: no cover - signal path
    global _stop
    _stop = True
    log.info("signal %s received: finishing the current job, then exiting", signum)


CHECKPOINT_CHECK_SECONDS = 60.0


def _checkpoint() -> None:
    """Sign an audit checkpoint when the interval has passed and the logs changed (no-op without a key)."""
    try:
        with session_scope() as db:
            c = maybe_checkpoint(db)
            if c is not None:
                log.info("audit checkpoint %s signed (audit event %s, %s custody chains)", c.seq, c.audit_seq, c.custody_chains)
    except Exception:  # pragma: no cover - a failed checkpoint must not stop evidence processing
        log.exception("audit checkpoint failed")


def main() -> None:
    logging.basicConfig(level=os.environ.get("NEXUS_LOG_LEVEL", "INFO"), format="%(asctime)s %(name)s %(levelname)s %(message)s")
    signal.signal(signal.SIGTERM, _handle)
    signal.signal(signal.SIGINT, _handle)
    problems = get_settings().production_problems()
    if problems:
        raise SystemExit("refusing to start in production: " + "; ".join(problems))
    name = f"{socket.gethostname()}:{os.getpid()}"
    poll = get_settings().worker_poll_seconds
    log.info("worker %s started", name)
    next_checkpoint = 0.0
    while not _stop:
        if time.monotonic() >= next_checkpoint:
            _checkpoint()
            next_checkpoint = time.monotonic() + CHECKPOINT_CHECK_SECONDS
        try:
            if not jobs.run_one(name):
                time.sleep(poll)
        except Exception:  # pragma: no cover - keep the worker alive across infrastructure errors
            log.exception("worker loop error")
            time.sleep(max(poll, 2.0))
    log.info("worker %s stopped", name)


if __name__ == "__main__":
    main()
