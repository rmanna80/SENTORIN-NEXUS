#!/usr/bin/env python3
"""Print a new ECDSA P-256 key for NEXUS_AUDIT_SIGNING_KEY (base64 PKCS#8) and, on stderr, its public key.

Keep the private value with the deployment's other secrets, never in the database or its backups: a person who
can rewrite the database must not also be able to sign. Keep the public key anywhere; it only verifies."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from security.checkpoints import Signer, generate_signing_key_b64  # noqa: E402

value = generate_signing_key_b64()
signer = Signer.from_b64(value)
print(value)
print(f"key id {signer.key_id}\n{signer.public_pem}", file=sys.stderr)
