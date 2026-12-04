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

log = logging.getLogger("nexus.worker")
_stop = False


def _handle(signum, frame):  # pragma: no cover - signal path
    global _stop
    _stop = True
    log.info("signal %s received: finishing the current job, then exiting", signum)


def main() -> None:
    logging.basicConfig(level=os.environ.get("NEXUS_LOG_LEVEL", "INFO"), format="%(asctime)s %(name)s %(levelname)s %(message)s")
    signal.signal(signal.SIGTERM, _handle)
    signal.signal(signal.SIGINT, _handle)
    name = f"{socket.gethostname()}:{os.getpid()}"
    poll = get_settings().worker_poll_seconds
    log.info("worker %s started", name)
    while not _stop:
        try:
            if not jobs.run_one(name):
                time.sleep(poll)
        except Exception:  # pragma: no cover - keep the worker alive across infrastructure errors
            log.exception("worker loop error")
            time.sleep(max(poll, 2.0))
    log.info("worker %s stopped", name)


if __name__ == "__main__":
    main()
