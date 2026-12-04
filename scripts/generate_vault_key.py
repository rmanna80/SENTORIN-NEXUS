#!/usr/bin/env python3
"""Print a new random AES-256 vault key (base64) for NEXUS_VAULT_KEY."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from security.encryption import generate_key_b64  # noqa: E402

print(generate_key_b64())
