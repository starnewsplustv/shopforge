#!/usr/bin/env python3
"""Milestone 2 acceptance demo over HTTP against a fresh stack started with
SHOPFORGE_ALLOW_FAULT_INJECTION=1 (so one export failure can be forced).

    SHOPFORGE_RESET=1 SHOPFORGE_ALLOW_FAULT_INJECTION=1 scripts/up.sh
    .venv/bin/python scripts/demo_m2.py
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from verify_exports import verify  # noqa: E402

H = lambda u: {"Authorization": f"Bearer dev-{u}"}
HOLES = [(40, 40, 10), (360, 40, 10), (40, 210, 10), (360, 210, 10)]
PAN_LABEL = "SYNTHETIC conveyor drip pan"


def hand(L, W, heights: dict, T, R, BD):
    """Bend-deduction hand calculation; heights maps side -> outside flange height."""
    ossb, ba = R + T, 2 * (R + T) - BD
    g = {s: h - BD for s, h in heights.items()}
    blank = [-g["-x"], -g["-y"], L + g["+x"], W + g["+y"]]
    notch = lambda s: ossb + g[s]
    area = (blank[2] - blank[0]) * (blank[3] - blank[1]) - sum(notch(a) * notch(b) for a in ("-x", "+x") for b in ("-y", "+y"))
    lines = [[[L - ossb + ba / 2, ossb], [L - ossb + ba / 2, W - ossb]], [[ossb - ba / 2, ossb], [ossb - ba / 2, W - ossb]],
             [[ossb, W - ossb + ba / 2], [L - ossb, W - ossb + ba / 2]], [[ossb, ossb - ba / 2], [L - ossb, ossb - ba / 2]]]
    return blank, area, lines


class Demo:
    def __init__(self, base, out: Path):
        self.c = httpx.Client(base_url=base, timeout=120)
        self.out = out
        self.steps = []
        self.timings = {}

    def check(self, step, ok, **d):
        self.steps.append({"step": step, "passed": bool(ok), **d})
        print(f"[{'PASS' if ok else 'FAIL'}] {step}" + (f"  {json.dumps(d, default=str)[:200]}" if d else ""))

    def job(self, user="shop-lead"):
        jid = next(j["id"] for j in self.c.get("/api/jobs", headers=H(user)).json() if j["asset_label"] == PAN_LABEL)
        return self.c.get(f"/api/jobs/{jid}", headers=H(user)).json()

    def rev(self, job, user="shop-lead"):
        return self.c.get(f"/api/jobs/{job['id']}/revisions/{job['current_revision_id']}", headers=H(user)).json()

    def get(self, url_json, name):
        p = self.out / name
        p.write_bytes(self.c.get(url_json["url"]).content)
        return p

    def edit(self, job, ops):
        r = self.rev(job, "fabricator")
        p = self.c.post(f"/api/jobs/{job['id']}/previews", json={"base_revision_id": r["id"], "operations": ops}, headers=H("fabricator")).json()
        while p["status"] in ("queued", "running"):
            time.sleep(0.05); p = self.c.get(f"/api/previews/{p['id']}", headers=H("fabricator")).json()
        a = self.c.post(f"/api/previews/{p['id']}/apply", headers=H("fabricator"))
        return p, a.json().get("revision")

    def release(self, rev, key):
        t0 = time.perf_counter()
        r = self.c.post(f"/api/revisions/{rev['id']}/releases", json={"request_key": key}, headers=H("shop-lead"))
        if r.status_code != 202:
            return r.status_code, r.json(), None
        rel = r.json()
        while rel["status"] in ("queued", "building"):
            time.sleep(0.1); rel = self.c.get(f"/api/releases/{rel['id']}", headers=H("shop-lead")).json()
        return 202, rel, round((time.perf_counter() - t0) * 1000)

    def run(self):
        job = self.job()
        r1 = self.rev(job)
        R1 = dict(T=2, R=2, BD=2 * 4 - math.pi / 2 * (2 + 0.44 * 2))
        blank, area, lines = hand(400, 250, {s: 50 for s in ("-x", "+x", "-y", "+y")}, **R1)
        self.check("seeded pan r1: flat blank equals hand calculation (493.0478 x 343.0478)", [round(v, 4) for v in r1["flat"]["blank_size_mm"]] == [493.0478, 343.0478],
                   blank=r1["flat"]["blank_size_mm"], ba=r1["flat"]["bend_allowance_mm"], bd=r1["flat"]["bend_deduction_mm"])
        step = self.get(self.c.get(f"/api/jobs/{job['id']}/revisions/{r1['id']}/files/step", headers=H("shop-lead")).json(), "pan-r1-draft.step")
        dxf = self.get(self.c.get(f"/api/jobs/{job['id']}/revisions/{r1['id']}/files/dxf", headers=H("shop-lead")).json(), "pan-r1-draft.dxf")
        rep = verify(str(step), str(dxf), [0, 0, 0, 400, 250, 50], HOLES, blank=blank, blank_area=area, bend_lines=lines)
        for c in rep["checks"]:
            self.check(f"r1 independent reader: {c['check']}", c["passed"])

        # Release refused before review; review binds the exact revision, measurements and recipe version.
        code, body, _ = self.release(r1, "demo-r1-early")
        self.check("release before review is refused", code == 409 and body["code"] == "NOT_REVIEWED")
        rv = self.c.post(f"/api/jobs/{job['id']}/revisions/{r1['id']}/review", json={"notes": "demo"}, headers=H("shop-lead")).json()
        self.check("shop lead approves r1", rv.get("state") == "reviewed", binding_recipe=rv["binding"]["bend_recipe"], measurements=len(rv["binding"]["measurements"]))

        # A failed export leaves no partial release; the retry reuses the same request.
        code, rel, ms = self.release(r1, "inject-pdf-failure-demo")
        f = self.c.get(f"/api/releases/{rel['id']}/files/pdf", headers=H("shop-lead"))
        j = self.job()
        self.check("forced PDF export failure leaves no release", rel["status"] == "failed" and rel["files"] == [] and f.status_code == 409
                   and not any(x["current"] for x in j["releases"]) and self.rev(j)["state"] == "reviewed", errors=[e["code"] for e in rel["errors"]])
        code, rel2, ms = self.release(r1, "inject-pdf-failure-demo")
        self.timings["release_export_roundtrip_ms"] = ms
        self.check("retry with the same request key publishes the same release", rel2["id"] == rel["id"] and rel2["status"] == "published" and rel2["attempts"] == 2, ms=ms)
        man = rel2["manifest"]
        files = {}
        for k in ("pdf", "dxf", "step", "manifest"):
            files[k] = self.get(self.c.get(f"/api/releases/{rel2['id']}/files/{k}", headers=H("tech")).json(), f"pan-r1-released.{'manifest.json' if k == 'manifest' else k}")
        ok = all(hashlib.sha256(files[k].read_bytes()).hexdigest() == next(x["sha256"] for x in man["files"] if x["kind"] == k) for k in ("pdf", "dxf", "step"))
        self.check("packet files match manifest checksums", ok, files=[(x["name"], x["sha256"][:12]) for x in man["files"]])
        self.check("packet DXF/STEP are byte-identical to the reviewed revision", next(x["sha256"] for x in man["files"] if x["kind"] == "dxf") == r1["artifacts"]["dxf"]["sha256"]
                   and next(x["sha256"] for x in man["files"] if x["kind"] == "step") == r1["artifacts"]["step"]["sha256"])
        self.check("PDF drawing present", files["pdf"].read_bytes()[:4] == b"%PDF", bytes=files["pdf"].stat().st_size)
        self.check("manifest records recipe, reviewer, measurements, layers", man["bend_recipe"]["version"] == 1 and man["review"]["reviewer"] == "shop-lead"
                   and len(man["measurements"]) == 5 and set(man["dxf"]["layers"]) == {"CUT", "BEND"} and man["synthetic"] is True)

        # Changed recipe -> new draft revision that needs its own review.
        p2, r2 = self.edit(self.job(), [{"op": "set_bend_recipe", "feature_id": "base", "recipe_id": "synthetic-a36-2mm", "version": 2}])
        code, body, _ = self.release(r2, "demo-r2")
        self.check("recipe change makes r2 draft; release refused until reviewed", r2["state"] == "draft" and code == 409 and body["code"] == "NOT_REVIEWED",
                   blank_r2=r2["flat"]["blank_size_mm"])
        # Changed dimension -> also a new draft revision.
        p3, r3 = self.edit(self.job(), [{"op": "set_flange_height", "feature_id": "flange.px", "height": {"value": 60, "unit": "mm"}}])
        code, body, _ = self.release(r3, "demo-r3-early")
        self.check("dimension change makes r3 draft; release refused until reviewed", r3["state"] == "draft" and code == 409)
        j = self.job()
        self.check("r1 packet stays current meanwhile", [x["revision_number"] for x in j["releases"] if x["current"]] == [1])
        self.c.post(f"/api/jobs/{j['id']}/revisions/{r3['id']}/review", json={}, headers=H("shop-lead"))
        code, rel3, ms3 = self.release(r3, "demo-r3")
        j = self.job()
        old = self.c.get(f"/api/releases/{rel2['id']}", headers=H("shop-lead")).json()
        self.check("r3 released; r1 packet superseded", rel3["status"] == "published" and old["superseded_by"] == rel3["id"]
                   and {r["number"]: r["state"] for r in j["revisions"]} == {1: "superseded", 2: "draft", 3: "released"})
        b3, a3, l3 = hand(400, 250, {"-x": 50, "+x": 60, "-y": 50, "+y": 50}, T=2, R=2, BD=2 * 4 - math.pi / 2 * (2 + 0.40 * 2))
        d3 = self.get(self.c.get(f"/api/releases/{rel3['id']}/files/dxf", headers=H("tech")).json(), "pan-r3-released.dxf")
        s3 = self.get(self.c.get(f"/api/releases/{rel3['id']}/files/step", headers=H("tech")).json(), "pan-r3-released.step")
        rep = verify(str(s3), str(d3), [0, 0, 0, 400, 250, 60], HOLES, blank=b3, blank_area=a3, bend_lines=l3)
        self.check("r3 packet (recipe v2, +X flange 60) matches hand calculation", rep["passed"], blank=b3, failed=[c["check"] for c in rep["checks"] if not c["passed"]])

        # Synthetic releases stay in the demo project.
        body = json.loads((ROOT / "fixtures/conveyor/pan_400x250/part_definition.json").read_text())
        nj = self.c.post("/api/jobs", json={"shop_id": "lawless", "site_id": "site-1", "asset_label": "real job placeholder", "part_definition": body,
                                            "measurements": json.loads((ROOT / "fixtures/conveyor/pan_400x250/measurements.json").read_text())}, headers=H("shop-lead")).json()
        for _ in range(200):
            jj = self.c.get(f"/api/jobs/{nj['job_id']}", headers=H("shop-lead")).json()
            if jj["current_revision_id"]:
                break
            time.sleep(0.1)
        r = self.c.post(f"/api/jobs/{nj['job_id']}/revisions/{jj['current_revision_id']}/review", json={}, headers=H("shop-lead"))
        self.check("synthetic recipe cannot be approved in a non-demo job", r.status_code == 422 and any(e["code"] == "SYNTHETIC_RECIPE" for e in r.json()["errors"]))
        return {"passed": all(s["passed"] for s in self.steps), "steps": self.steps, "timings": self.timings}


def main():
    out = ROOT / "docs" / "results"
    files = out / "m2-files"; files.mkdir(parents=True, exist_ok=True)
    res = Demo("http://127.0.0.1:8000", files).run()
    res["ran_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    (out / "m2-acceptance.json").write_text(json.dumps(res, indent=1, default=str))
    print("ACCEPTANCE", "PASSED" if res["passed"] else "FAILED", f"({sum(s['passed'] for s in res['steps'])}/{len(res['steps'])} checks)")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
