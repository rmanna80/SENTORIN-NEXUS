#!/usr/bin/env python3
"""Download the pinned local model files and verify their SHA-256.

This is the only step that needs network access, and it contacts only the model's
official release URL. On an air-gapped system, copy the file into NEXUS_MODELS_DIR by
hand; the application verifies the same checksum before loading it."""
from __future__ import annotations

import hashlib
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engines.vision import detect  # noqa: E402
from nexus_core.config import get_settings  # noqa: E402


def main() -> int:
    dest = get_settings().models_dir / detect.MODEL_FILE
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        print(f"downloading {detect.MODEL_URL}")
        urllib.request.urlretrieve(detect.MODEL_URL, dest)  # noqa: S310 - fixed https URL
    digest = hashlib.sha256(dest.read_bytes()).hexdigest()
    if digest != detect.MODEL_SHA256:
        print(f"CHECKSUM MISMATCH for {dest}: {digest} (expected {detect.MODEL_SHA256}); deleting", file=sys.stderr)
        dest.unlink()
        return 1
    print(f"ok  {dest.name}  sha256:{digest}  licence:{detect.MODEL_LICENSE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
