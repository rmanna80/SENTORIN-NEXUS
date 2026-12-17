#!/usr/bin/env python3
"""End-to-end smoke test against a RUNNING installation, over HTTP, as a user would reach it.

    python scripts/smoke_test.py --url http://127.0.0.1:8000 --email you@dept.example --password '...'

Creates one clearly labelled test case, uploads one small text file, waits for the worker to process it, adds and
closes a task, reads the briefing, downloads a disclosure package and checks every hash in it. Exit code 0 only if
every step passes. The test case stays in the system (evidence is never deleted); archive it afterwards.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import sys
import time
import zipfile

import httpx


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--email", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--wait", type=int, default=180, help="seconds to wait for the worker")
    a = ap.parse_args()
    c = httpx.Client(base_url=a.url.rstrip("/") + "/api/v1", timeout=60)
    steps: list[tuple[str, bool, str]] = []

    def step(name: str, ok: bool, detail: str = "") -> bool:
        steps.append((name, ok, detail))
        print(("ok    " if ok else "FAIL  ") + name + (f"  ({detail})" if detail else ""), flush=True)
        return ok

    try:
        r = c.get("/system/health")
        if not step("API answers its health check", r.status_code == 200, str(r.status_code)):
            return 1
        r = c.post("/auth/login", json={"email": a.email, "password": a.password})
        if not step("sign in", r.status_code == 200 and "access_token" in r.json(), str(r.status_code)):
            return 1
        c.headers["Authorization"] = "Bearer " + r.json()["access_token"]
        number = f"SMOKE-{int(time.time())}"
        r = c.post("/cases", json={"case_number": number, "title": "Installation smoke test (not a real case)"})
        if not step("create a case", r.status_code == 201, r.text[:120] if r.status_code != 201 else number):
            return 1
        cid = r.json()["id"]
        body = (f"SMOKE TEST NOTE (not evidence)\n\nWritten by scripts/smoke_test.py for case {number}.\n"
                "The loading dock door was locked at 6 pm on Friday. Contact desk 555-0142.\n").encode()
        r = c.post("/evidence/upload", data={"case_id": cid, "acquired_by": "smoke test"}, files=[("files", ("smoke_note.txt", body, "text/plain"))])
        ok = r.status_code == 201 and r.json()["accepted"] == 1
        if not step("upload a file", ok, r.text[:160] if not ok else "sha256 recorded " + r.json()["items"][0]["sha256"][:12]):
            return 1
        step("recorded hash matches what was sent", r.json()["items"][0]["sha256"] == hashlib.sha256(body).hexdigest())
        eid, status, t0 = r.json()["items"][0]["id"], "", time.time()
        while time.time() - t0 < a.wait:
            status = next(e["status"] for e in c.get("/evidence", params={"case_id": cid}).json()["items"] if e["id"] == eid)
            if status in ("completed", "requires_review", "failed"):
                break
            time.sleep(2)
        step("worker processes the file", status == "completed", f"status {status} after {time.time() - t0:.0f} s")
        try:        # a photograph too, where the imaging library is installed (always, inside the API container): exercises OCR and the object model
            from PIL import Image, ImageDraw

            im = Image.new("RGB", (900, 500), (205, 208, 200))
            d = ImageDraw.Draw(im)
            d.rectangle((60, 60, 420, 300), fill=(120, 90, 70))
            d.text((480, 120), "DOCK 3  UNIT 14", fill=(10, 10, 10))
            png = io.BytesIO()
            im.save(png, format="PNG")
            r2 = c.post("/evidence/upload", data={"case_id": cid}, files=[("files", ("smoke_photo.png", png.getvalue(), "image/png"))])
            pid, pst, t1 = r2.json()["items"][0]["id"], "", time.time()
            while time.time() - t1 < a.wait:
                pst = next(e["status"] for e in c.get("/evidence", params={"case_id": cid}).json()["items"] if e["id"] == pid)
                if pst in ("completed", "requires_review", "failed"):
                    break
                time.sleep(2)
            step("worker processes a photograph", pst in ("completed", "requires_review"), f"status {pst} after {time.time() - t1:.0f} s")
        except ImportError:
            print("skip  photograph step (Pillow is not installed where this script runs)")
        r = c.get(f"/evidence/{eid}/file")
        step("original downloads byte-for-byte", r.status_code == 200 and r.content == body, str(r.status_code))
        r = c.get("/search", params={"case_id": cid, "q": "loading dock door"})
        step("search finds its text", r.status_code == 200 and "dock" in r.text, str(r.status_code))
        r = c.post("/actions", json={"case_id": cid, "title": "Smoke test task"})
        ok = r.status_code == 201
        step("add a task", ok, r.text[:120] if not ok else "")
        if ok:
            aid = r.json()["id"]
            step("closing without an outcome is refused", c.patch(f"/actions/{aid}", json={"status": "done"}).status_code == 400)
            step("closing with an outcome works", c.patch(f"/actions/{aid}", json={"status": "done", "outcome": "Smoke test completed normally."}).status_code == 200)
        r = c.get("/briefing", params={"case_id": cid})
        step("briefing", r.status_code == 200 and r.json()["counts"]["evidence"] >= 1, str(r.status_code))
        r = c.get("/disclosure/package", params={"case_id": cid})
        ok = r.status_code == 200
        if step("disclosure package downloads", ok, f"{len(r.content)} bytes" if ok else r.text[:160]):
            z = zipfile.ZipFile(io.BytesIO(r.content))
            lines = [ln.split("  ", 1) for ln in z.read("manifest.sha256").decode().splitlines()]
            bad = [p for d, p in lines if hashlib.sha256(z.read(p)).hexdigest() != d]
            step("every hash in the package checks out", not bad and any(p.startswith("evidence/") for _, p in lines), f"{len(lines)} files")
        r = c.get("/audit/verify")
        if r.status_code == 200:
            step("audit chain intact", bool(r.json().get("ok")), f"{r.json().get('checked')} events")
        else:
            print(f"skip  audit chain check (needs an administrator or auditor; got {r.status_code})")
        step("archive the test case", c.patch(f"/cases/{cid}", json={"status": "archived"}).status_code == 200)
    except httpx.HTTPError as e:
        step("reach the API", False, f"{type(e).__name__}: {e}")
    failed = [n for n, ok, _ in steps if not ok]
    print(f"\n{len(steps) - len(failed)} of {len(steps)} steps passed" + (f"; FAILED: {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
