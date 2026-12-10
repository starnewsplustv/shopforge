#!/usr/bin/env python3
"""Milestone 1 acceptance demo, run over HTTP against a live stack (scripts/up.sh, fresh seed).

    .venv/bin/python scripts/demo_m1.py [--base http://127.0.0.1:8000] [--out docs/results]

Steps and expected outputs are listed in docs/demo-m1.md. Writes a JSON report
with every measured value and exits non-zero if any acceptance check fails.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import statistics
import sys
import threading
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from verify_exports import verify  # noqa: E402

HOLES = [(25, 25, 10), (275, 25, 10), (25, 115, 10), (275, 115, 10)]
H = lambda u: {"Authorization": f"Bearer dev-{u}"}
RESIZE = lambda size, unit="mm", axis="x", edge="-x": {"op": "resize_base", "feature_id": "base", "axis": axis, "size": {"value": size, "unit": unit}, "fixed_edge": edge}


class Demo:
    def __init__(self, base: str, out: Path):
        self.c = httpx.Client(base_url=base, timeout=60)
        self.out = out
        self.steps: list[dict] = []

    def check(self, step: str, ok: bool, **detail):
        self.steps.append({"step": step, "passed": bool(ok), **detail})
        print(f"[{'PASS' if ok else 'FAIL'}] {step}" + (f"  {json.dumps(detail, default=str)[:220]}" if detail else ""))

    def job(self, user="fabricator"):
        jid = self.c.get("/api/jobs", headers=H(user)).json()[0]["id"]
        return self.c.get(f"/api/jobs/{jid}", headers=H(user)).json()

    def rev(self, job, rid=None, user="fabricator"):
        return self.c.get(f"/api/jobs/{job['id']}/revisions/{rid or job['current_revision_id']}", headers=H(user)).json()

    def preview(self, job, base_id, ops, user="fabricator"):
        t0 = time.perf_counter()
        p = self.c.post(f"/api/jobs/{job['id']}/previews", json={"base_revision_id": base_id, "operations": ops}, headers=H(user))
        if p.status_code != 201:
            return p.json() | {"http_status": p.status_code}, None
        p = p.json()
        while p["status"] in ("queued", "running"):
            time.sleep(0.03)
            p = self.c.get(f"/api/previews/{p['id']}", headers=H(user)).json()
        return p, round((time.perf_counter() - t0) * 1000, 1)

    def download(self, job, rev, kind, name):
        u = self.c.get(f"/api/jobs/{job['id']}/revisions/{rev['id']}/files/{kind}", headers=H("fabricator")).json()
        path = self.out / name
        path.write_bytes(self.c.get(u["url"]).content)
        return path, u

    def run(self) -> dict:
        job = self.job()
        r1 = self.rev(job)
        b1 = r1["part_definition"]["features"][0]
        self.check("seeded r1 is 300x140x3 with four locked holes", r1["number"] == 1 and (b1["width_mm"], b1["height_mm"]) == (300, 140)
                   and all(l["held"] for l in r1["lock_report"]) and len(r1["lock_report"]) == 4,
                   holes=[(l["feature_id"], l["locked_x_mm"], l["locked_y_mm"]) for l in r1["lock_report"]])
        self.check("source measurements attached", len(job["measurements"]) == 4, measurements=[(m["id"], m["entered_text"], m["entered_unit"], m["source_type"]) for m in job["measurements"]])

        # Two drafters preview against r1 at the same time.
        pa, ms_a = self.preview(job, r1["id"], [RESIZE(360)])
        self.check("preview: +X edge to X=360, -X datum fixed", pa["status"] == "succeeded", rebuild_roundtrip_ms=ms_a,
                   dimension_changes=pa["dimension_changes"], locks_held=sum(l["held"] for l in pa["lock_report"]))
        pb, _ = self.preview(job, r1["id"], [RESIZE(6, "in", "y", "-y")], user="shop-lead")
        self.check("inch entry: 6 in normalizes to 152.4 mm", pb["status"] == "succeeded" and pb["normalized_inputs"][0]["normalized_mm"] == 152.4,
                   normalized_inputs=pb["normalized_inputs"])

        a = self.c.post(f"/api/previews/{pa['id']}/apply", headers=H("fabricator"))
        r2 = a.json()["revision"]
        b2 = r2["part_definition"]["features"][0]
        self.check("apply -> r2 360x140, holes unchanged", a.status_code == 201 and r2["number"] == 2 and (b2["x_min_mm"], b2["width_mm"]) == (0, 360)
                   and [(h["x_mm"], h["y_mm"]) for h in r2["part_definition"]["features"][1:]] == [(25, 25), (275, 25), (25, 115), (275, 115)])

        conflict = self.c.post(f"/api/previews/{pb['id']}/apply", headers=H("shop-lead"))
        job_after = self.job()
        r2_again = self.rev(job_after)
        self.check("conflicting apply refused; r2 intact", conflict.status_code == 409 and conflict.json()["code"] == "STALE_PREVIEW"
                   and job_after["current_revision_id"] == r2["id"] and r2_again == r2, http_status=conflict.status_code, code=conflict.json().get("code"))

        p270, _ = self.preview(job, r2["id"], [RESIZE(270)])
        self.check("preview shrink to 270 mm fails (right-hand holes outside)", p270["status"] == "rejected"
                   and {e.get("feature_id") for e in p270["errors"] if e["code"] == "HOLE_OUTSIDE_BOUNDARY"} == {"hole.lr", "hole.ur"},
                   errors=[e["message"] for e in p270["errors"]])
        self.check("r2 still current after rejected preview", self.job()["current_revision_id"] == r2["id"])

        # Reload the job from scratch and reopen both files with independent readers.
        fresh = httpx.Client(base_url=str(self.c.base_url), timeout=60)
        jid = fresh.get("/api/jobs", headers=H("tech")).json()[0]["id"]
        rj = fresh.get(f"/api/jobs/{jid}", headers=H("tech")).json()
        rr = fresh.get(f"/api/jobs/{jid}/revisions/{rj['current_revision_id']}", headers=H("tech")).json()
        self.check("reloaded job shows r2", rr["number"] == 2 and rr["id"] == r2["id"])
        step, us = self.download(job, rr, "step", "r2.step")
        dxf, ud = self.download(job, rr, "dxf", "r2.dxf")
        rep = verify(str(step), str(dxf), [0, 0, 0, 360, 140, 3], HOLES)
        for c in rep["checks"]:
            self.check(f"independent reader: {c['check']}", c["passed"], **{k: v for k, v in c.items() if k not in ("check", "passed")})
        self.check("downloaded bytes match revision manifest", us["sha256"] == rr["artifacts"]["step"]["sha256"] and ud["sha256"] == rr["artifacts"]["dxf"]["sha256"],
                   step_sha256=us["sha256"], dxf_sha256=ud["sha256"], step_name=us["filename"], dxf_name=ud["filename"])

        # Preview latency on the plate: 20 previews, warm worker, sequential with a short think time.
        lat, kernel = [], []
        for i in range(20):
            p, ms = self.preview(job, r2["id"], [RESIZE(330 + i)])
            lat.append(ms); kernel.append(p["timings_ms"])
            time.sleep(0.4)
        q = statistics.quantiles(lat, n=20)
        # API responsiveness while a rebuild is running
        health: list[float] = []
        stop = threading.Event()
        def ping():
            while not stop.is_set():
                t0 = time.perf_counter(); self.c.get("/api/healthz"); health.append((time.perf_counter() - t0) * 1000); time.sleep(0.01)
        t = threading.Thread(target=ping); t.start()
        self.preview(job, r2["id"], [RESIZE(345)])
        stop.set(); t.join()
        perf = {"preview_roundtrip_ms": {"n": len(lat), "median": statistics.median(lat), "p95": q[18], "max": max(lat)},
                "worker_breakdown_ms_median": {k: statistics.median(t[k] for t in kernel if k in t) for k in ("queue_wait_ms", "kernel_and_checks", "step", "dxf", "glb", "process_wall")},
                "healthz_during_rebuild_ms": {"n": len(health), "max": round(max(health), 1), "median": round(statistics.median(health), 1)}}
        self.check("p95 preview round trip < 2000 ms (plate, warm worker)", perf["preview_roundtrip_ms"]["p95"] < 2000, **perf)
        return {"passed": all(s["passed"] for s in self.steps), "steps": self.steps, "performance": perf}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--out", default=str(ROOT / "docs" / "results"))
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    files = out / "m1-files"; files.mkdir(exist_ok=True)
    res = Demo(a.base, files).run()
    res["ran_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    (out / "m1-acceptance.json").write_text(json.dumps(res, indent=1, default=str))
    print("ACCEPTANCE", "PASSED" if res["passed"] else "FAILED", f"({sum(s['passed'] for s in res['steps'])}/{len(res['steps'])} checks)")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
