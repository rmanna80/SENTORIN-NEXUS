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

from engines.audio import transcribe as stt  # noqa: E402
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
    return fetch_whisper()


def fetch_whisper() -> int:
    """Speech-to-text: Whisper tiny.en int8 ONNX files, extracted from the sherpa-onnx release archive."""
    import tarfile
    import tempfile

    d = get_settings().models_dir / stt.WHISPER_DIR
    d.mkdir(parents=True, exist_ok=True)
    if not all((d / n).exists() for n in stt.WHISPER_FILES):
        print(f"downloading {stt.WHISPER_URL}")
        with tempfile.NamedTemporaryFile(suffix=".tar.bz2") as tmp:
            urllib.request.urlretrieve(stt.WHISPER_URL, tmp.name)  # noqa: S310 - fixed https URL
            with tarfile.open(tmp.name, "r:bz2") as tar:
                for m in tar.getmembers():
                    name = Path(m.name).name
                    if m.isfile() and name in stt.WHISPER_FILES:  # extract by basename only: no archive path is trusted
                        src = tar.extractfile(m)
                        (d / name).write_bytes(src.read())
    rc = 0
    for name, sha in stt.WHISPER_FILES.items():
        f = d / name
        digest = hashlib.sha256(f.read_bytes()).hexdigest() if f.exists() else "missing"
        if digest != sha:
            print(f"CHECKSUM MISMATCH for {f}: {digest} (expected {sha})", file=sys.stderr)
            f.unlink(missing_ok=True)
            rc = 1
        else:
            print(f"ok  {stt.WHISPER_DIR}/{name}  sha256:{digest}  licence:{stt.WHISPER_LICENSE}")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
