#!/usr/bin/env python3
"""Performance benchmarks. Every figure is measured on the machine that runs this script.

    python -m evaluations.benchmarks.throughput --suite small     # 100 mixed files
    python -m evaluations.benchmarks.throughput --suite all       # 100, 1,000 mixed; 10,000 text; large PDF; 1 h video; concurrency

Each scenario runs in its own fresh installation (temporary data directory, SQLite unless
NEXUS_BENCH_DATABASE_URL is set). Results are appended to evaluations/results/benchmarks.json.
Mixed corpora are 5 % photographs (1280x860 JPEG, OCR + detection, whole image + tiles) and 95 % short
text documents - the mix is stated because photographs dominate processing time.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import platform
import random
import resource
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

WORDS = ("gate dock pallet crate invoice camera alarm panel door guard supervisor delivery truck ramp office ledger sensor battery "
         "contractor forklift bay yard floodlight padlock roller shutter canteen dispatch weighbridge mezzanine stair plant store").split()


def _doc(i: int, rng: random.Random) -> bytes:
    lines = [f"FICTIONAL BENCHMARK DOCUMENT {i:06d}", ""]
    for _ in range(rng.randint(4, 9)):
        lines.append(" ".join(rng.choice(WORDS) for _ in range(rng.randint(8, 18))).capitalize() + f" at {rng.randint(0, 23):02d}:{rng.randint(0, 59):02d} on 2026-03-{rng.randint(1, 28):02d}.")
        lines.append("")
    lines.append(f"Reference BM-{i:06d}-{rng.randint(1000, 9999)}.")
    return "\n".join(lines).encode()


def _fresh(env_extra: dict | None = None):
    """Import the application against a brand-new data directory."""
    data = Path(tempfile.mkdtemp(prefix="nexus-bench-"))
    os.environ.update({"NEXUS_DATA_DIR": str(data), "NEXUS_DATABASE_URL": os.environ.get("NEXUS_BENCH_DATABASE_URL", ""), "NEXUS_LLM_PROVIDER": "none",
                       **(env_extra or {})})
    from nexus_core import config, db

    config.reset_settings()
    db.reset_engine()
    import agents.coordinator  # noqa: F401
    import agents.orchestrator  # noqa: F401
    from nexus_core.db import Base, create_all, get_engine

    if os.environ.get("NEXUS_BENCH_DATABASE_URL"):
        Base.metadata.drop_all(get_engine())
    create_all()
    return data


def _setup_case(db, number: str):
    from sqlalchemy import select

    from nexus_core.models import Case, CaseMembership, Organization, Role, User
    from security.authn import hash_password
    from security.authorization import seed_roles

    seed_roles(db)
    org = Organization(name="Benchmark Org")
    db.add(org)
    db.flush()
    user = User(org_id=org.id, email="bench@nexus.bench", full_name="Bench", password_hash=hash_password("Bench-Password-123"),
                role_id=db.execute(select(Role).where(Role.name == "supervisor")).scalar_one().id)
    db.add(user)
    db.flush()
    case = Case(org_id=org.id, created_by=user.id, case_number=number, title="Benchmark (fictional)", is_synthetic=True)
    db.add(case)
    db.flush()
    db.add(CaseMembership(case_id=case.id, user_id=user.id, access="lead", added_by=user.id))
    db.commit()
    return user, case


def _checkpoint(out: dict, phase: str) -> None:
    """Persist partial measurements: a run that is stopped later still shows what it completed."""
    path = ROOT / "evaluations" / "results" / "benchmark_partial.json"
    path.write_text(json.dumps({**out, "last_completed_phase": phase}, indent=1), encoding="utf-8")


def corpus(n: int, image_fraction: float) -> dict:
    from sqlalchemy import func, select

    from agents import coordinator, orchestrator
    from datasets.synthetic import builders as B
    from engines.retrieval.search import search
    from nexus_core import jobs
    from nexus_core.db import session_factory
    from nexus_core.models import AnalysisJob, DocumentPassage, Evidence
    from nexus_core.storage import Vault

    data = _fresh()
    rng = random.Random(n)
    n_img = int(n * image_fraction)
    out: dict = {"scenario": f"{n} evidence files", "files": n, "photographs": n_img, "text_documents": n - n_img}
    try:
        with session_factory()() as db:
            user, case = _setup_case(db, f"BENCH-{n}")
            vault = Vault()
            images = [B.jpeg(B.scene(10_000 + i, texts=[((80, 80), f"BENCH {i:04d}", 48)])) for i in range(n_img)]
            t0 = time.perf_counter()
            for i in range(n):
                payload, name = (images[i], f"img_{i:05d}.jpg") if i < n_img else (_doc(i, rng), f"doc_{i:06d}.txt")
                coordinator.ingest(db, vault, case=case, user=user, stream=io.BytesIO(payload), filename=name, acquisition={"acquired_by": "bench"})
                db.commit()
            out["ingest_seconds"] = round(time.perf_counter() - t0, 2)
            out["ingest_files_per_second"] = round(n / out["ingest_seconds"], 1)
            t1 = time.perf_counter()
            jobs.drain(worker="bench")
            out["processing_seconds_single_worker"] = round(time.perf_counter() - t1, 2)
            out["processing_files_per_second_single_worker"] = round(n / out["processing_seconds_single_worker"], 2)
            db.expire_all()
            _checkpoint(out, "processed")
            status = dict(db.execute(select(Evidence.status, func.count()).where(Evidence.case_id == case.id).group_by(Evidence.status)).all())
            out["final_status"] = status
            out["failed_jobs"] = db.execute(select(func.count(AnalysisJob.id)).where(AnalysisJob.status == "failed")).scalar_one()
            out["passages_indexed"] = db.execute(select(func.count(DocumentPassage.id)).where(DocumentPassage.case_id == case.id)).scalar_one()
            lat = []
            for q in ("alarm panel door", "invoice camera contractor", "BM-000042", "forklift battery bay", "padlock gate guard"):
                for _ in range(3):
                    s = time.perf_counter()
                    search(db, case.id, q, limit=10)
                    lat.append((time.perf_counter() - s) * 1000)
            out["search_latency_ms"] = {"median": round(statistics.median(lat), 1), "max": round(max(lat), 1), "queries": len(lat)}
            _checkpoint(out, "searched")
            t2 = time.perf_counter()
            parent = orchestrator.start(db, org_id=case.org_id, case_id=case.id, requested_by=user.id)
            db.commit()
            jobs.drain(worker="bench")
            db.refresh(parent)
            out["comprehensive_analysis"] = {"status": parent.status, "seconds": round(time.perf_counter() - t2, 2), "error": parent.error[:200],
                                             "contradiction_candidates": parent.result.get("steps", {}).get("contradictions", {}).get("conflicts"),
                                             "image_pairs_compared": parent.result.get("steps", {}).get("cross_image", {}).get("pairs_compared")}
            dbfile = data / "nexus.db"
            out["database_bytes"] = dbfile.stat().st_size if dbfile.exists() else None
            out["vault_bytes"] = vault.usage_bytes()
    finally:
        shutil.rmtree(data, ignore_errors=True)
    out["peak_rss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
    return out


def large_pdf(pages: int = 300) -> dict:
    import pymupdf

    from agents import coordinator
    from nexus_core import jobs
    from nexus_core.db import session_factory
    from nexus_core.models import Evidence
    from nexus_core.storage import Vault

    data = _fresh()
    rng = random.Random(7)
    doc = pymupdf.open()
    for i in range(pages):
        left = doc.new_page().insert_textbox(pymupdf.Rect(50, 50, 545, 790), _doc(i, rng).decode(), fontsize=9)
        assert left >= 0, "benchmark page text must fit on the page"
    blob = doc.tobytes()
    out = {"scenario": f"single {pages}-page text PDF", "bytes": len(blob)}
    try:
        with session_factory()() as db:
            user, case = _setup_case(db, "BENCH-PDF")
            ev = coordinator.ingest(db, Vault(), case=case, user=user, stream=io.BytesIO(blob), filename="large.pdf")
            db.commit()
            t = time.perf_counter()
            jobs.drain(worker="bench")
            out["processing_seconds"] = round(time.perf_counter() - t, 2)
            db.refresh(ev)
            out["status"] = db.get(Evidence, ev.id).status
            out["pages_per_second"] = round(pages / out["processing_seconds"], 1)
    finally:
        shutil.rmtree(data, ignore_errors=True)
    return out


def long_video(minutes: int = 60) -> dict:
    from sqlalchemy import select

    from agents import coordinator
    from nexus_core import jobs
    from nexus_core.db import session_factory
    from nexus_core.models import Evidence, Observation
    from nexus_core.storage import Vault

    data = _fresh()
    out: dict = {"scenario": f"{minutes}-minute video (synthetic test pattern, 320x240, 5 fps, with tone audio)"}
    try:
        vid = data / "long.mp4"
        t = time.perf_counter()
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=320x240:rate=5:duration={minutes * 60}",
                        "-f", "lavfi", "-i", f"sine=frequency=440:duration={minutes * 60}", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(vid)],
                       check=True, capture_output=True)
        out["generation_seconds_not_part_of_result"] = round(time.perf_counter() - t, 1)
        out["bytes"] = vid.stat().st_size
        with session_factory()() as db:
            user, case = _setup_case(db, "BENCH-VID")
            with open(vid, "rb") as f:
                t0 = time.perf_counter()
                ev = coordinator.ingest(db, Vault(), case=case, user=user, stream=f, filename="long.mp4")
                db.commit()
                out["ingest_seconds"] = round(time.perf_counter() - t0, 2)
            t1 = time.perf_counter()
            jobs.drain(worker="bench")
            out["processing_seconds"] = round(time.perf_counter() - t1, 2)
            db.expire_all()  # the worker used its own session
            out["status"] = db.get(Evidence, ev.id).status
            prof = db.execute(select(Observation).where(Observation.evidence_id == ev.id, Observation.kind == "video_profile")).scalar_one_or_none()
            if prof:
                out.update({k: prof.data[k] for k in ("sample_fps", "frames", "scenes", "keyframes")})
            out["realtime_factor"] = round(minutes * 60 / out["processing_seconds"], 1)
            out["note"] = "sampling is capped by NEXUS_MAX_VIDEO_FRAMES (400), so long videos are sampled below 1 fps and flagged for review"
    finally:
        shutil.rmtree(data, ignore_errors=True)
    return out


def concurrency(users: int = 8, requests_each: int = 25) -> dict:
    """Real HTTP against a real uvicorn process: concurrent investigators searching and asking questions."""
    import httpx

    from agents import coordinator
    from nexus_core import jobs
    from nexus_core.db import session_factory
    from nexus_core.storage import Vault

    data = _fresh({"NEXUS_RATE_LIMIT_PER_MINUTE": "1000000", "NEXUS_LOGIN_RATE_LIMIT_PER_MINUTE": "1000000"})
    rng = random.Random(3)
    port = 8791
    out: dict = {"scenario": f"{users} concurrent sessions x {requests_each} requests (search and assistant), one API process, 300-document case"}
    proc = None
    try:
        with session_factory()() as db:
            user, case = _setup_case(db, "BENCH-CONC")
            for i in range(300):
                coordinator.ingest(db, Vault(), case=case, user=user, stream=io.BytesIO(_doc(i, rng)), filename=f"doc_{i:04d}.txt")
                db.commit()
            jobs.drain(worker="bench")
            case_id = case.id
        proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "apps.api.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
                                cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        base = f"http://127.0.0.1:{port}/api/v1"
        for _ in range(60):
            try:
                if httpx.get(f"{base}/system/health", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.5)
        token = httpx.post(f"{base}/auth/login", json={"email": "bench@nexus.bench", "password": "Bench-Password-123"}, timeout=30).json()["access_token"]
        h = {"Authorization": f"Bearer {token}"}
        lat: dict[str, list[float]] = {"search": [], "chat": []}
        errors: list[int] = []
        lock = threading.Lock()

        def session(seed: int) -> None:
            r = random.Random(seed)
            with httpx.Client(timeout=120) as c:
                for i in range(requests_each):
                    q = " ".join(r.choice(WORDS) for _ in range(3))
                    t = time.perf_counter()
                    if i % 5 == 4:
                        resp = c.post(f"{base}/chat", json={"case_id": case_id, "question": f"Where is the {q} mentioned?"}, headers=h)
                        kind = "chat"
                    else:
                        resp = c.get(f"{base}/search", params={"q": q, "case_id": case_id}, headers=h)
                        kind = "search"
                    with lock:
                        lat[kind].append((time.perf_counter() - t) * 1000)
                        if resp.status_code != 200:
                            errors.append(resp.status_code)

        threads = [threading.Thread(target=session, args=(i,)) for i in range(users)]
        t0 = time.perf_counter()
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        wall = time.perf_counter() - t0
        total = sum(len(v) for v in lat.values())
        out.update({"requests": total, "errors": len(errors), "wall_seconds": round(wall, 2), "requests_per_second": round(total / wall, 1)})
        for k, v in lat.items():
            v.sort()
            out[f"{k}_latency_ms"] = {"n": len(v), "median": round(statistics.median(v), 1), "p95": round(v[int(len(v) * 0.95) - 1], 1), "max": round(v[-1], 1)}
    finally:
        if proc:
            proc.terminate()
            proc.wait(timeout=20)
        shutil.rmtree(data, ignore_errors=True)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--suite", choices=["small", "medium", "large", "pdf", "video", "concurrency", "all"], default="small")
    a = ap.parse_args()
    plan = {"small": [lambda: corpus(100, 0.05)], "medium": [lambda: corpus(1000, 0.05)], "large": [lambda: corpus(10_000, 0.0)], "pdf": [large_pdf],
            "video": [long_video], "concurrency": [concurrency]}
    plan["all"] = plan["small"] + plan["pdf"] + plan["video"] + plan["concurrency"] + plan["medium"] + plan["large"]
    path = ROOT / "evaluations" / "results" / "benchmarks.json"
    hw = {"cpu_count": os.cpu_count(), "platform": platform.platform(), "python": platform.python_version(), "gpu": "none" if not shutil.which("nvidia-smi") else "nvidia",
          "database": "postgresql" if os.environ.get("NEXUS_BENCH_DATABASE_URL") else "sqlite", "workers": 1}
    for fn in plan[a.suite]:
        res = fn()
        res.update({"run_at": datetime.now(UTC).isoformat(timespec="seconds"), "hardware": hw})
        print(json.dumps(res, indent=1))
        existing = json.loads(path.read_text()) if path.exists() else []
        existing = [e for e in existing if e["scenario"] != res["scenario"]] + [res]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(existing, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
