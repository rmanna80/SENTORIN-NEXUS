"""Load the fictional "Lantern Quay" demonstration case into a NEXUS installation."""
from __future__ import annotations

import io
import json
import secrets
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from agents import coordinator, orchestrator
from agents.hypothesis_analyst import analyze_hypothesis
from datasets.synthetic import generate as gen
from nexus_core import jobs
from nexus_core.models import Case, CaseMembership, Hypothesis, Organization, Role, User
from nexus_core.storage import Vault
from security.audit import audit
from security.authn import hash_password
from security.authorization import seed_roles

DEFAULT_DIR = Path(__file__).resolve().parent / "generated"
DEMO_EMAIL = "demo.investigator@nexus.demo"
THEORY = ("The alarm panel recorded the rear door opening at the loading dock at 21:12. A blue van was parked beside the loading dock gate. "
          "The crate bearing Serial No. KX-4471-B was moved to bay 4. The cameras were switched off because the entry was planned in advance.")


def ensure_dataset(directory: Path = DEFAULT_DIR) -> dict:
    truth = directory / "ground_truth.json"
    if not truth.exists():
        return gen.generate(directory)
    return json.loads(truth.read_text())


def load(db: Session, directory: Path = DEFAULT_DIR, *, email: str = DEMO_EMAIL, password: str | None = None, role: str = "supervisor",
         log=print) -> dict:
    """Creates the demo user (if needed) and the demo case, and ingests every file. Commits as it goes."""
    gt = ensure_dataset(directory)
    seed_roles(db)
    if db.execute(select(Case).where(Case.case_number == gt["case"]["case_number"])).scalar_one_or_none():
        raise RuntimeError(f"demo case {gt['case']['case_number']} already exists")
    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    created_password = None
    if user is None:
        org = db.execute(select(Organization).where(Organization.name == "Demonstration Unit (fictional)")).scalar_one_or_none()
        if org is None:
            org = Organization(name="Demonstration Unit (fictional)")
            db.add(org)
            db.flush()
        created_password = password or secrets.token_urlsafe(12) + "-Aa1"
        user = User(org_id=org.id, email=email, full_name="Demo Investigator", password_hash=hash_password(created_password),
                    role_id=db.execute(select(Role).where(Role.name == role)).scalar_one().id)
        db.add(user)
        db.flush()
        audit(db, actor="demo-loader", action="user.create", org_id=org.id, target_type="user", target_id=user.id, detail={"role": role})
    case = Case(org_id=user.org_id, created_by=user.id, is_synthetic=True, **gt["case"])
    db.add(case)
    db.flush()
    db.add(CaseMembership(case_id=case.id, user_id=user.id, access="lead", added_by=user.id))
    audit(db, actor=user.id, action="case.create", org_id=user.org_id, case_id=case.id, target_type="case", target_id=case.id,
          detail={"case_number": case.case_number, "synthetic": True})
    db.commit()
    vault, ids = Vault(), {}
    for name in gt["files"]:
        acq = {} if name in gt.get("acquisition_missing_for", []) else {
            "acquired_by": "Demo Officer (fictional)", "acquired_at": "2026-03-15 08:30", "acquired_from": "Fictional scene", "method": "synthetic generator"}
        ev = coordinator.ingest(db, vault, case=case, user=user, stream=io.BytesIO((directory / name).read_bytes()), filename=name,
                                description="Fictional demonstration evidence", acquisition=acq, synthetic=True)
        db.commit()
        ids[name] = ev.id
    h = Hypothesis(org_id=case.org_id, case_id=case.id, origin="investigator", statement=gt.get("theory", THEORY), author_id=user.id)
    db.add(h)
    db.commit()
    log(f"demo case {case.case_number}: {len(ids)} fictional evidence files queued for local processing")
    return {"case_id": case.id, "org_id": case.org_id, "user_id": user.id, "email": email, "password": created_password, "evidence": ids,
            "hypothesis_id": h.id, "ground_truth": gt}


def process_and_analyse(db: Session, info: dict, log=print) -> AnalysisSummary:
    """Run every queued job in this process (no separate worker needed), then the comprehensive analysis."""
    n = 0
    while jobs.run_one("demo-loader"):
        n += 1
        if n % 10 == 0:
            log(f"  processed {n} evidence items")
    db.expire_all()
    analyze_hypothesis(db, db.get(Hypothesis, info["hypothesis_id"]))
    parent = orchestrator.start(db, org_id=info["org_id"], case_id=info["case_id"], requested_by=info["user_id"])
    db.commit()
    jobs.drain(worker="demo-loader")
    db.refresh(parent)
    return AnalysisSummary(parent.status, parent.error, parent.result)


class AnalysisSummary:
    def __init__(self, status: str, error: str, result: dict):
        self.status, self.error, self.result = status, error, result
