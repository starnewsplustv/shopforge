#!/usr/bin/env python3
"""Milestone 4 acceptance demo (AR alignment), as far as it can run without a phone.

What runs here: the frame contract, the alignment gate and the AR package/check log, end to end over
HTTP, with marker sightings SIMULATED by the Kotlin field core (separate JVM process per session).
What does not: camera, ARCore marker detection, real tracking, real overlay error. Those device checks
stay pending in docs/hardware-checks.md.

    SHOPFORGE_RESET=1 scripts/up.sh
    (cd apps/android && gradle -q :core:replayJar)
    .venv/bin/python scripts/demo_m4.py
"""
from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
import time
from pathlib import Path

import httpx

from shopforge_contracts.frames import rigid, to_col_major

ROOT = Path(__file__).resolve().parents[1]
JAR = ROOT / "apps/android/core/build/libs/shopforge-replay.jar"
H = lambda u: {"Authorization": f"Bearer dev-{u}"}
PAN = "SYNTHETIC conveyor drip pan"
# Marker on the conveyor frame leg at job (200, 0, 150), face toward -Y; references measured by hand, never used to align.
MARKER = {"type": "apriltag_36h11", "size_mm": 120, "marker_from_job": to_col_major(rigid(rx_deg=90, t=(-200, -150, 0))),
          "placement_note": "SYNTHETIC: bolted to the left frame leg, 150 mm above the pan datum",
          "reference_points": [{"id": "R1", "label": "frame corner at pan datum", "job_mm": [0, 0, 0]},
                               {"id": "R2", "label": "right leg bolt", "job_mm": [600, 0, 0]},
                               {"id": "R3", "label": "rear rail bolt", "job_mm": [600, 400, 40]},
                               {"id": "R4", "label": "drive guard corner", "job_mm": [80, 380, 300]}]}


class Demo:
    def __init__(self, base):
        self.base, self.c, self.steps = base, httpx.Client(base_url=base, timeout=60), []

    def check(self, step, ok, **d):
        self.steps.append({"step": step, "passed": bool(ok), **d})
        print(f"[{'PASS' if ok else 'FAIL'}] {step}" + (f"  {json.dumps(d, default=str)[:220]}" if d else ""))

    def phone(self, *args):
        p = subprocess.run(["java", "-jar", str(JAR), *args], capture_output=True, text=True, timeout=300)
        line = next((l for l in reversed(p.stdout.splitlines()) if l.startswith("{")), None)
        if not line:
            print(p.stderr[-2000:])
        return json.loads(line) if line else {}


def main(base="http://127.0.0.1:8000"):
    d = Demo(base)
    job = next(j for j in d.c.get("/api/jobs", headers=H("tech")).json() if j["asset_label"] == PAN)
    jid = job["id"]

    # release r1 so the AR package loads a released revision (M2 path)
    j = d.c.get(f"/api/jobs/{jid}", headers=H("shop-lead")).json()
    rev = j["current_revision_id"]
    d.c.post(f"/api/jobs/{jid}/revisions/{rev}/review", json={"notes": "M4 demo"}, headers=H("shop-lead"))
    rel = d.c.post(f"/api/revisions/{rev}/releases", json={"request_key": "m4-demo"}, headers=H("shop-lead")).json()
    for _ in range(240):
        rel = d.c.get(f"/api/releases/{rel['id']}", headers=H("shop-lead")).json()
        if rel["status"] not in ("queued", "building"):
            break
        time.sleep(0.25)
    d.check("pan r1 released (packet the crew will align)", rel["status"] == "published", status=rel["status"])

    bad = {**MARKER, "marker_from_job": to_col_major([[1, 0, 0, 0], [0, -1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]])}
    r = d.c.put(f"/api/jobs/{jid}/markers/M1", json=bad, headers=H("tech"))
    d.check("a mirrored marker transform is refused", r.status_code == 422)
    m = d.c.put(f"/api/jobs/{jid}/markers/M1", json=MARKER, headers=H("tech")).json()
    d.check("first visit: job origin stored as T_marker_from_job with 4 independent references", m.get("version") == 1 and len(m["reference_points"]) == 4)

    pkg = d.c.get(f"/api/jobs/{jid}/ar-package", headers=H("tech")).json()
    d.check("AR package loads the released revision, its mesh, marker and install notes",
            pkg["revision"]["state"] == "released" and pkg["markers"][0]["version"] == 1 and len(pkg["installation_notes"]) > 0,
            revision=pkg["revision"]["label"], notes=len(pkg["installation_notes"]))

    common = ["align", "--api", base, "--job", jid]
    a = d.phone(*common, "--token", "dev-tech", "--device", "phone-A", "--seed", "11")
    b = d.phone(*common, "--token", "dev-shop-lead", "--device", "phone-B", "--seed", "23")
    d.check("two users, separate sessions: both load the same released revision and the GLB hash matches",
            a.get("glb_ok") and b.get("glb_ok") and a["revision"]["id"] == b["revision"]["id"] == pkg["revision"]["id"])
    d.check("both overlays verified against independent references",
            a["server"]["status"] == "VERIFIED" and b["server"]["status"] == "VERIFIED",
            a_max_mm=round(a["max_error_mm"], 2), b_max_mm=round(b["max_error_mm"], 2))
    restart = d.phone(*common, "--token", "dev-tech", "--device", "phone-A", "--seed", "37")
    d.check("cold restart: a new session reacquires and re-verifies", restart["server"]["status"] == "VERIFIED", max_mm=round(restart["max_error_mm"], 2))

    moved = d.phone(*common, "--token", "dev-tech", "--device", "phone-A", "--seed", "41", "--bump-mm", "12")
    d.check("marker bumped 12 mm: still detected, but the reference check marks the overlay unverified",
            moved["server"]["status"] == "UNVERIFIED" and any("off by" in x for x in moved["server"]["reasons"]),
            max_mm=round(moved["max_error_mm"], 1))
    limited = d.phone(*common, "--token", "dev-tech", "--device", "phone-A", "--seed", "43", "--tracking", "LIMITED")
    d.check("degraded tracking: overlay unverified, prompt to realign", limited["server"]["status"] == "UNVERIFIED"
            and "tracking LIMITED" in limited["server"]["reasons"])
    few = d.phone(*common, "--token", "dev-tech", "--device", "phone-A", "--seed", "47", "--sightings", "1")
    d.check("one marker sighting is not enough to verify", few["server"]["status"] == "UNVERIFIED")
    manual = d.phone(*common, "--token", "dev-tech", "--device", "phone-A", "--seed", "53", "--manual")
    d.check("manual alignment is labelled MANUAL, never verified", manual["server"]["status"] == "MANUAL")

    log = d.c.get(f"/api/jobs/{jid}/alignment-checks", headers=H("fabricator")).json()["checks"]
    d.check("every attempt is logged with device, revision, marker version, tracking and residuals",
            len(log) == 7 and all(c["residuals"] and c["device_id"] and c["revision_number"] == 1 for c in log),
            statuses=[c["status"] for c in log])

    # re-setting the origin (marker had to move) makes v2; earlier checks keep v1
    m2 = d.c.put(f"/api/jobs/{jid}/markers/M1", json={**MARKER, "placement_note": "re-mounted after guard work"}, headers=H("tech")).json()
    after = d.phone(*common, "--token", "dev-tech", "--device", "phone-A", "--seed", "59")
    log = d.c.get(f"/api/jobs/{jid}/alignment-checks", headers=H("fabricator")).json()["checks"]
    d.check("re-set origin is versioned; old checks keep their marker version", m2["version"] == 2 and after["server"]["marker_version"] == 2
            and sum(c["marker_version"] == 1 for c in log) == 7)

    bench = d.phone("benchmark", "--trials", "100", "--seed", "7")
    (ROOT / "docs/results/m4-ar-benchmark-SIMULATED.json").write_text(json.dumps(bench, indent=1) + "\n")
    res = {r["setup"]: r for r in bench["results"]}
    d.check("SIMULATED benchmark: no overlay is ever marked verified while really off by more than the limit",
            sum(r["false_verified"] for r in bench["results"]) == 0, trials=100 * len(res))
    d.check("SIMULATED benchmark: a moved marker is never verified", res["moved-marker-12mm"]["verified"] == 0)

    passed = sum(s["passed"] for s in d.steps)
    out = {"milestone": 4, "ran_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "base": base,
           "environment": "cloud container; marker sightings and reference taps are SIMULATED by the Kotlin field core; no camera, no ARCore, no device",
           "passed": passed, "total": len(d.steps), "steps": d.steps}
    (ROOT / "docs/results/m4-acceptance.json").write_text(json.dumps(out, indent=2, default=str) + "\n")
    print(f"\n{passed}/{len(d.steps)} checks passed -> docs/results/m4-acceptance.json")
    return 0 if passed == len(d.steps) else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
