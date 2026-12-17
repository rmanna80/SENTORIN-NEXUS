#!/usr/bin/env python3
"""Identifier extraction scored against a second-source corpus (datasets/synthetic/corpus).

    python -m evaluations.run_corpus                       # 10 cases, seed 7, fresh temporary installation
    python -m evaluations.run_corpus --cases 25 --seed 11 --out results.json

The corpus generator comes from a different project (Panopticon) and was written for that project, not with NEXUS's
detectors in view; the earlier evaluations lacked that (both of their cases were written alongside the detectors). The
same tool wrote both projects, so this is a second source, not an independent one in the strict sense.
Each case is loaded into a fresh installation exactly as an investigator would load it (every file through the normal
ingest path), processed by the real local engines, and the Identifier Index is compared with the ground truth:

* **recall** - of the people, telephone numbers and e-mail addresses that the ground truth knows AND that appear in the
  case's readable text (scanned pages excluded), how many the index lists for that case (people: full name, and
  surname only);
* **precision** - of what the index lists, how much belongs to a person in the ground truth (a telephone number or e-mail
  address of someone in it, a name whose surname is someone's in it; officers and detectives named in reports count).
  Agency and business numbers and addresses are not people in the ground truth, so this is a lower bound.

Small fictional samples: a baseline to watch for regressions and to compare methods, not field accuracy.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _digits(s: str) -> str:
    d = re.sub(r"\D", "", s)
    return d[-10:]


def readable_text(path: Path) -> str:
    """The text a reader can select in a file (no OCR): what an extractor can be expected to find without reading
    images. Scanned pages contribute nothing here, so what appears only in them is not counted as expected."""
    if path.suffix == ".docx":
        import docx

        return "\n".join(p.text for p in docx.Document(str(path)).paragraphs)
    if path.suffix == ".pdf":
        import pymupdf

        with pymupdf.open(str(path)) as d:
            return "".join(page.get_text() for page in d)
    return path.read_text(encoding="utf-8", errors="replace")


def score(gt: dict, index_by_case: dict[str, list[dict]], texts: dict[str, str]) -> dict:
    """``texts``: case ref -> readable text of all its files. Expected = what the ground truth knows AND the text shows."""
    world_phones = {_digits(p["phone"]) for p in gt["people"] if p.get("phone")}
    world_emails = {p["email"].lower() for p in gt["people"] if p.get("email")}
    world_surnames = {p["last"].lower() for p in gt["people"]}
    for c in gt["cases"]:
        for name in (c["officer"], c["detective"]):
            world_surnames.add(name.split()[-1].lower().strip(".,"))
    t: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    misses: dict[str, list[str]] = defaultdict(list)
    for c in gt["cases"]:
        items = index_by_case.get(c["ref"], [])
        names = {i["key"] for i in items if i["kind"] == "person"}
        phones = {_digits(i["key"]) for i in items if i["kind"] == "phone"}
        emails = {i["key"].lower() for i in items if i["kind"] == "email_address"}
        text = texts.get(c["ref"], "")
        low, digits = text.lower(), re.sub(r"\D", "", text)
        for p in gt["people"]:
            full = f"{p['first']} {p['last']}".lower()
            if full in low:
                t["person_full_name"]["expected"] += 1
                if any(n == full or (n.startswith(p["first"].lower() + " ") and n.endswith(" " + p["last"].lower())) for n in names):
                    t["person_full_name"]["found"] += 1
                else:
                    misses["person_full_name"].append(f"{c['ref']}: {p['first']} {p['last']}")
            if re.search(rf"\b{re.escape(p['last'].lower())}\b", low):
                t["person_surname"]["expected"] += 1
                t["person_surname"]["found"] += any(n.split()[-1] == p["last"].lower() for n in names)
            if p.get("phone") and _digits(p["phone"]) in digits:
                t["phone"]["expected"] += 1
                if _digits(p["phone"]) in phones:
                    t["phone"]["found"] += 1
                else:
                    misses["phone"].append(f"{c['ref']}: {p['phone']}")
            if p.get("email") and p["email"].lower() in low:
                t["email_address"]["expected"] += 1
                if p["email"].lower() in emails:
                    t["email_address"]["found"] += 1
                else:
                    misses["email_address"].append(f"{c['ref']}: {p['email']}")
        for n in names:
            t["person_listed"]["listed"] += 1
            t["person_listed"]["in_world"] += n.split()[-1] in world_surnames
        for ph in phones:
            t["phone_listed"]["listed"] += 1
            t["phone_listed"]["in_world"] += ph in world_phones
        for em in emails:
            t["email_listed"]["listed"] += 1
            t["email_listed"]["in_world"] += em in world_emails

    def ratio(a: int, b: int) -> float | None:
        return round(a / b, 3) if b else None

    return {
        "recall": {k: {"found": t[k]["found"], "expected": t[k]["expected"], "recall": ratio(t[k]["found"], t[k]["expected"])}
                   for k in ("person_full_name", "person_surname", "phone", "email_address")},
        "precision": {k: {"listed": t[k]["listed"], "in_ground_truth": t[k]["in_world"], "precision": ratio(t[k]["in_world"], t[k]["listed"])}
                      for k in ("person_listed", "phone_listed", "email_listed")},
        "examples_missed": {k: v[:10] for k, v in misses.items()},
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cases", type=int, default=10)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--keep", type=Path, help="installation directory to keep (default: a temporary one)")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    data = a.keep or Path(tempfile.mkdtemp(prefix="nexus-eval-corpus-"))
    os.environ.update({"NEXUS_DATA_DIR": str(data), "NEXUS_DATABASE_URL": os.environ.get("NEXUS_EVAL_DATABASE_URL", ""),
                       "NEXUS_LLM_PROVIDER": "none", "NEXUS_PERSON_INDEX": "true"})
    from sqlalchemy import select

    import agents.coordinator  # noqa: F401  (registers job handlers)
    import agents.orchestrator  # noqa: F401
    from agents import coordinator, entity_index
    from datasets.synthetic.corpus.render import generate
    from nexus_core import jobs
    from nexus_core.db import create_all, session_factory
    from nexus_core.models import Case, CaseMembership, Organization, Role, User
    from nexus_core.storage import Vault
    from security.authn import hash_password
    from security.authorization import seed_roles

    corpus = data / "corpus"
    manifest = generate(a.seed, a.cases, corpus)
    gt = json.loads((corpus / "ground_truth.json").read_text())
    create_all()
    t0 = time.time()
    case_ids: dict[str, str] = {}
    with session_factory()() as db:
        seed_roles(db)
        org = Organization(name="Corpus Evaluation (fictional)")
        db.add(org)
        db.flush()
        role = db.execute(select(Role).where(Role.name == "supervisor")).scalar_one()
        user = User(org_id=org.id, email="corpus@eval.local", full_name="Corpus Evaluator", password_hash=hash_password("Corpus-Eval-Pass-1"), role_id=role.id)
        db.add(user)
        db.flush()
        for c in manifest["cases"]:
            case = Case(org_id=org.id, case_number=c["ref"], title=c["title"], description=c["summary"], is_synthetic=True, created_by=user.id)
            db.add(case)
            db.flush()
            db.add(CaseMembership(case_id=case.id, user_id=user.id, access="lead", added_by=user.id))
            case_ids[c["ref"]] = case.id
        db.commit()
        vault = Vault()
        for f in manifest["files"]:
            case = db.get(Case, case_ids[f["case_ref"]])
            coordinator.ingest(db, vault, case=case, user=user, stream=io.BytesIO((corpus / f["path"]).read_bytes()),
                               filename=Path(f["path"]).name, description=f["title"], synthetic=True)
            db.commit()
        n = 0
        while jobs.run_one("corpus-eval"):
            n += 1
        db.expire_all()
        index_by_case = {ref: entity_index.index(db, cid)["items"] for ref, cid in case_ids.items()}
    elapsed = round(time.time() - t0, 1)
    texts: dict[str, str] = defaultdict(str)
    for f in manifest["files"]:
        texts[f["case_ref"]] += "\n" + readable_text(corpus / f["path"])
    result = {"seed": a.seed, "cases": len(manifest["cases"]), "files": len(manifest["files"]), "jobs_run": n, "seconds": elapsed,
              "generator": f"datasets/synthetic/corpus {manifest['generator_version']}", **score(gt, index_by_case, texts)}
    text = json.dumps(result, indent=1)
    print(text)
    if a.out:
        a.out.write_text(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
