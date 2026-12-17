#!/usr/bin/env python3
"""Download the real, public test data used by evaluations/run_public.py. Nothing is added to this repository.

    python scripts/fetch_public_data.py [--dir data/public]

Everything comes from public GitHub repositories and is fetched with git (only the files needed):

  * tabula-java test PDFs          real-world PDFs with tables and the correct cell values (tabulapdf/tabula-java)
  * Checkbook LA archive           a real Los Angeles city payment ledger, ~159,000 rows (datadesk/checkbook-la-watchdog)
  * one Enron mailbox              2,364 real e-mail messages released by a US regulator and long used in research
                                   (mirrored in shenzhun/creating-enron-spam-corpus-from-raw-data)
  * 40 SROIE receipts              real scanned shop receipts with their totals and dates (zzzDavid/ICDAR-2019-SROIE)

This is real public data, not case evidence. The e-mail and receipts contain real people's names and addresses:
keep them out of the repository, out of screenshots and out of any demonstration. Check each source's own terms
before using it for anything beyond local testing.
"""
from __future__ import annotations

import argparse
import subprocess
import tarfile
from pathlib import Path

SOURCES = {
    "tabula-java": ("https://github.com/tabulapdf/tabula-java.git", ["/src/test/resources/technology/tabula/*.pdf", "/src/test/resources/technology/tabula/csv/*"]),
    "checkbook-la-watchdog": ("https://github.com/datadesk/checkbook-la-watchdog.git", ["/csv/eCheckbook Data.csv", "/csv/Neighborhood Council Expenditures.csv", "/README.md"]),
    "enron-raw": ("https://github.com/shenzhun/creating-enron-spam-corpus-from-raw-data.git", ["/raw/spam/lokay-m.tar.gz"]),
    "ICDAR-2019-SROIE": ("https://github.com/zzzDavid/ICDAR-2019-SROIE.git", None),     # paths chosen after listing
}


def git(*a: str, cwd: Path | None = None, lazy: bool = True) -> str:
    env = None if lazy else {**__import__("os").environ, "GIT_NO_LAZY_FETCH": "1"}
    return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True, env=env).stdout


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", type=Path, default=Path("data/public"))
    a = ap.parse_args()
    a.dir.mkdir(parents=True, exist_ok=True)
    for name, (url, paths) in SOURCES.items():
        dest = a.dir / name
        if not dest.exists():
            print("cloning", name, flush=True)
            git("clone", "--quiet", "--depth", "1", "--filter=blob:none", "--no-checkout", url, str(dest))
        if paths is None:       # every 15th receipt, 40 in all, with its answer file
            imgs = sorted(p for p in git("ls-tree", "-r", "HEAD", "--name-only", cwd=dest, lazy=False).splitlines() if p.startswith("data/img/"))[::15][:40]
            paths = [f"/{p}" for p in imgs] + [f"/data/key/{Path(p).stem}.json" for p in imgs]
        git("sparse-checkout", "set", "--no-cone", *paths, cwd=dest)
        git("checkout", "--quiet", "HEAD", cwd=dest)
    mail = a.dir / "enron-mail"
    if not mail.exists():
        with tarfile.open(a.dir / "enron-raw/raw/spam/lokay-m.tar.gz") as t:
            t.extractall(mail, filter="data")
    print("public data ready in", a.dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
