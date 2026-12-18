#!/usr/bin/env python3
"""One-command loader for the fictional demonstration case.

    python scripts/load_demo.py            # generate (if needed), ingest, process locally, analyse
    python scripts/load_demo.py --queue-only   # ingest only; a running worker does the processing

Creates the user demo.investigator@nexus.demo if it does not exist and prints its generated password once
(or uses NEXUS_DEMO_PASSWORD). All demo evidence is flagged and labelled as fictional throughout the UI and reports."""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import agents.coordinator  # noqa: E402,F401
import agents.orchestrator  # noqa: E402,F401
from datasets.synthetic import loader  # noqa: E402
from nexus_core.db import session_factory  # noqa: E402
from nexus_core.schema import prepare_schema  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--queue-only", action="store_true")
    ap.add_argument("--dir", type=Path, default=loader.DEFAULT_DIR)
    a = ap.parse_args()
    prepare_schema()   # brings a development database up to date first; refuses if a production one is behind
    t0 = time.time()
    with session_factory()() as db:
        try:
            info = loader.load(db, a.dir, password=os.environ.get("NEXUS_DEMO_PASSWORD"))
        except RuntimeError as e:
            print(e, file=sys.stderr)
            return 1
        if info["password"]:
            print(f"demo sign-in: {info['email']} / {info['password']}   (shown once; change it under Settings)")
        if a.queue_only:
            print("queued. Start a worker (python -m apps.worker), then press RUN COMPREHENSIVE CASE ANALYSIS in the case.")
            return 0
        res = loader.process_and_analyse(db, info)
        steps = res.result.get("steps", {})
        print(f"analysis {res.status} in {time.time() - t0:.0f} s {res.error}")
        fin = steps.get("finalize", {})
        if fin:
            cov = fin["coverage"]
            print(f"coverage: {len(cov['analyzed'])} analysed, {len(cov['failed'])} failed, {len(cov['excluded'])} excluded of {cov['total']}")
            print("findings by category:", fin["findings_by_category"])
    return 0 if a.queue_only or res.status == "succeeded" else 2


if __name__ == "__main__":
    raise SystemExit(main())
