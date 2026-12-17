#!/usr/bin/env python3
"""Dependency licensing gate for the Python runtime dependencies (ported from Panopticon, D14).

    python scripts/check_licenses.py

Walks the installed dependency tree of `sentorin-nexus` (runtime only: development extras are not shipped), reads each
package's licence from its metadata and checks it against license-policy.json. Exit 1 if anything is copyleft,
non-commercial or unknown without a reviewed entry. Reviewed entries whose decision is still open are listed as
warnings on every run, so they are not forgotten."""
from __future__ import annotations

import importlib.metadata as md
import json
import re
import sys
from pathlib import Path

from packaging.markers import default_environment
from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parent.parent
ALIASES = {
    "mit license": "MIT", "mit": "MIT", "mit no attribution": "MIT-0", "isc license": "ISC", "isc license (iscl)": "ISC",
    "apache software license": "Apache-2.0", "apache license 2.0": "Apache-2.0", "apache 2.0": "Apache-2.0", "apache-2": "Apache-2.0",
    "apache licensed, as found in the license file": "Apache-2.0", "bsd": "BSD-3-Clause", "bsd license": "BSD-3-Clause",
    "python software foundation license": "PSF-2.0", "hpnd": "MIT-CMU",
}
COPYLEFT = re.compile(r"\b(A?GPL|LGPL|GNU|SSPL|EUPL|OSL|CC-BY-NC|Commons Clause|BUSL)", re.IGNORECASE)


def normalize(name: str) -> str:
    return ALIASES.get(name.strip().lower(), name.strip())


def allowed(expression: str, permitted: set[str]) -> bool:
    terms = re.split(r"\s+AND\s+", expression.replace("(", " ").replace(")", " ").strip())
    return all(any(normalize(a) in permitted for a in re.split(r"\s+OR\s+", t.strip())) for t in terms)


def licence_of(dist: md.Distribution) -> str:
    meta = dict(dist.metadata.json)
    if meta.get("license_expression"):
        return str(meta["license_expression"])
    text = str(meta.get("license") or "").strip()
    if text and len(text) <= 80 and "\n" not in text:
        return text
    classifiers = [c.split("::")[-1].strip() for c in meta.get("classifier") or []
                   if c.startswith("License ::") and c.split("::")[-1].strip() != "OSI Approved"]
    return " OR ".join(normalize(c) for c in classifiers) or "UNKNOWN"


def runtime_distributions(root: str = "sentorin-nexus") -> dict[str, md.Distribution]:
    env = {**default_environment(), "extra": ""}
    found: dict[str, md.Distribution] = {}
    todo = [root]
    while todo:
        name = todo.pop()
        key = name.lower().replace("_", "-")
        if key in found:
            continue
        try:
            dist = md.distribution(name)
        except md.PackageNotFoundError:
            continue  # not installed on this platform (its marker excluded it)
        found[key] = dist
        for r in dist.requires or []:
            req = Requirement(r)
            if req.marker is None or req.marker.evaluate(env):
                todo.append(req.name)
    found.pop(root, None)
    return found


def main() -> int:
    policy = json.loads((ROOT / "license-policy.json").read_text())
    permitted, reviewed = set(policy["allowed"]), policy.get("reviewed", {})
    problems, open_decisions = [], []
    dists = runtime_distributions()
    for key, dist in sorted(dists.items()):
        entry = reviewed.get(f"pypi:{key}")
        lic = licence_of(dist)
        if entry is not None:
            if "OPEN" in entry.get("decision", ""):
                open_decisions.append(f"{key}: {entry['license']} - {entry['decision']}")
            continue
        if COPYLEFT.search(lic):
            problems.append(f"{key}: {lic} (copyleft or non-commercial)")
        elif not allowed(lic, permitted):
            problems.append(f"{key}: {lic} (not in the allowed list)")
    for line in open_decisions:
        print(f"  OPEN DECISION  {line}", file=sys.stderr)
    for line in problems:
        print(f"  {line}", file=sys.stderr)
    if problems:
        print(f"{len(problems)} runtime dependencies need a licence review (license-policy.json).", file=sys.stderr)
        return 1
    print(f"{len(dists)} runtime dependencies checked; all allowed or reviewed ({len(open_decisions)} reviewed with an open decision).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
