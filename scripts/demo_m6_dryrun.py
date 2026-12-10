#!/usr/bin/env python3
"""Milestone 6 DRY RUN on synthetic data: walks the Lawless pilot sequence end to end so the pilot day
only has to swap in real data. It is not the pilot. Needs a fresh stack and the replay jar.

    SHOPFORGE_RESET=1 scripts/up.sh
    .venv/bin/python scripts/demo_m6_dryrun.py

Sequence: real-job gate -> field capture (typed + voice-assisted entry) -> shop lead verifies values ->
review and release the pan -> drawing and cut-import checks (the DXF is re-read by the independent
reader as a stand-in for the waterjet CAM import) -> marker and return visit by a SECOND technician ->
fit result -> pilot report. Writes docs/results/m6-dryrun-report.{json,md}.
"""
from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "scripts"))
from demo_m4 import MARKER  # noqa: E402
from verify_exports import check_dxf  # noqa: E402

from shopforge_contracts.capture import manifest_from_script  # noqa: E402

JAR = ROOT / "apps/android/core/build/libs/shopforge-replay.jar"
H = lambda u: {"Authorization": f"Bearer dev-{u}"}
PAN = "SYNTHETIC conveyor drip pan"
SCRIPT = ROOT / "fixtures/captures/pan_visit_1/script.json"


class Demo:
    def __init__(self, base):
        self.base, self.c, self.steps = base, httpx.Client(base_url=base, timeout=120), []

    def check(self, step, ok, **d):
        self.steps.append({"step": step, "passed": bool(ok), **d})
        print(f"[{'PASS' if ok else 'FAIL'}] {step}" + (f"  {json.dumps(d, default=str)[:220]}" if d else ""))

    def phone(self, *args):
        p = subprocess.run(["java", "-jar", str(JAR), *args], capture_output=True, text=True, timeout=300)
        line = next((l for l in reversed(p.stdout.splitlines()) if l.startswith("{")), None)
        if p.returncode != 0 and not line:
            print(p.stderr[-2000:])
        return (json.loads(line) if line else {}), p.returncode


def render_md(rep: dict, steps: list[dict]) -> str:
    L = [f"# Pilot report: {rep['job']['asset_label']}", "", f"**{rep['job']['kind']}.** Generated {dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')}.",
         "Synthetic data and simulated AR sightings; no Lawless data, phone, waterjet or install was involved." if rep["job"]["is_synthetic"] else "", "",
         "## Pilot criteria", "", "| | Item | Evidence |", "|---|---|---|"]
    L += [f"| {'✓' if c['met'] else '○'} | {c['item']} | {c['evidence'] or ''} |" for c in rep["criteria"]]
    t = rep["timeline"]
    L += ["", "## Measure to packet", "", f"Capture started {t['first_capture_started']}, synced {t['first_capture_synced']}, reviewed {t['first_review']}, "
          f"packet r{t['first_packet_revision']} published {t['first_packet_published']}: **{t['measure_to_packet_minutes']} min** "
          "(dry run: steps ran back to back, so this is software time only)."]
    L += ["", "## Typed vs voice-assisted entry", "", "| Method | Values | Median s | Median edits | Verified | Rejected |", "|---|---|---|---|---|---|"]
    L += [f"| {k} | {v['values']} | {v['median_seconds']} | {v['median_edits_before_confirm']} | {v['verified']} | {v['rejected_by_shop_lead']} |"
          for k, v in rep["entry_comparison"].items()]
    L += ["", "Entry times come from the recorded fixture, not from people. The pilot compares real times and how often the shop lead rejects a value."]
    L += ["", "## AR return visits", "", "| User | Captured this job | Checks | Verified | Unverified | Median worst ref mm | Devices |", "|---|---|---|---|---|---|---|"]
    L += [f"| {u} | {'yes' if v['captured_this_job'] else 'no'} | {v['checks']} | {v['verified']} | {v['unverified']} | {v['median_worst_error_mm']} | {', '.join(v['devices'])} |"
          for u, v in rep["ar"]["by_user"].items()]
    L += ["", "## Packet checks", "", "| Kind | Result | Tool | Measured |", "|---|---|---|---|"]
    L += [f"| {c['kind']} | {c['result']} | {c['tool'] or ''} | " + "; ".join(f"{m['label']}: {m['measured_mm']} vs {m['expected_mm']} ({m['diff_mm']:+})" for m in c["measured"]) + " |"
          for c in rep["release_checks"]]
    L += ["", "## Fit corrections", ""]
    for f in rep["fit_corrections"]:
        what = f["action"] + (f" {f['feature_id']}" if f["feature_id"] else "") + (f" {f['delta_mm']} mm" if f["delta_mm"] is not None else "")
        L.append(f"- {what}: {f['notes'] or ''} ({f['reported_by']})")
    L += ["", "## Dry-run checks", "", "| Check | Result |", "|---|---|"] + [f"| {s['step']} | {'pass' if s['passed'] else 'FAIL'} |" for s in steps]
    return "\n".join(L) + "\n"


def main(base="http://127.0.0.1:8000"):
    d = Demo(base)
    c = d.c

    # 0. A real (non-synthetic) job refuses field data until Lawless's authorization is recorded.
    plate = ROOT / "fixtures/conveyor/plate_300x140"
    real = c.post("/api/jobs", json={"shop_id": "lawless", "site_id": "site-1", "asset_label": "real job placeholder (no data)",
                                     "part_definition": json.loads((plate / "part_definition.json").read_text()),
                                     "members": [{"user_id": "tech", "roles": ["view", "capture"]}]}, headers=H("shop-lead")).json()
    script = json.loads(SCRIPT.read_text())
    files = {p["file"]: (SCRIPT.parent / p["file"]).read_bytes() for p in script["photos"]}
    files["note_drain.wav"] = (SCRIPT.parent / "note_drain.wav").read_bytes()
    man, _ = manifest_from_script(script, files, job_id=real["job_id"], capture_id=str(uuid.uuid4()), started_at="2026-12-10T15:00:00Z")
    r = c.post(f"/api/jobs/{real['job_id']}/captures", json=man, headers=H("tech"))
    d.check("real job: capture refused until a pilot authorization is recorded", r.status_code == 403 and r.json()["code"] == "PILOT_NOT_AUTHORIZED")

    job = next(j for j in c.get("/api/jobs", headers=H("tech")).json() if j["asset_label"] == PAN)
    jid = job["id"]
    t0 = time.perf_counter()

    # 1. Field capture on the phone core (offline store, then sync), with entry methods recorded per value.
    store = tempfile.mkdtemp(prefix="sf-m6-")
    _, rc1 = d.phone("capture", "--store", store, "--script", str(SCRIPT), "--job", jid)
    _, rc2 = d.phone("sync", "--store", store, "--api", base, "--token", "dev-tech")
    ev = c.get(f"/api/jobs/{jid}/evidence", headers=H("shop-lead")).json()
    field = [m for m in ev["measurements"] if m.get("capture_id")]
    d.check("field capture synced from the phone core", rc1 == 0 and rc2 == 0 and len(field) == 3, measurements=len(field))

    # 2. Shop lead checks each field value against its photo and verifies it.
    for m in field:
        c.post(f"/api/jobs/{jid}/measurements/{m['id']}/verification", json={"status": "verified", "note": "dry run: checked against photo"}, headers=H("shop-lead"))
    ev = c.get(f"/api/jobs/{jid}/evidence", headers=H("shop-lead")).json()
    d.check("shop lead verified every field value", all(m["verification_status"] == "verified" for m in ev["measurements"] if m.get("capture_id")))

    # 3. Review and release the pan.
    j = c.get(f"/api/jobs/{jid}", headers=H("shop-lead")).json()
    rev = c.get(f"/api/jobs/{jid}/revisions/{j['current_revision_id']}", headers=H("shop-lead")).json()
    c.post(f"/api/jobs/{jid}/revisions/{rev['id']}/review", json={"notes": "dry run review"}, headers=H("shop-lead"))
    rel = c.post(f"/api/revisions/{rev['id']}/releases", json={"request_key": "m6-dryrun"}, headers=H("shop-lead")).json()
    for _ in range(480):
        rel = c.get(f"/api/releases/{rel['id']}", headers=H("shop-lead")).json()
        if rel["status"] not in ("queued", "building"):
            break
        time.sleep(0.25)
    d.check("pan packet released", rel["status"] == "published", revision=rev["number"], seconds_since_capture=round(time.perf_counter() - t0, 1))

    # 4. Drawing check and cut import. The DXF is re-read by the independent reader (stand-in for the waterjet CAM import).
    out = ROOT / "docs/results/m6-files"
    out.mkdir(parents=True, exist_ok=True)
    f = c.get(f"/api/releases/{rel['id']}/files/dxf", headers=H("shop-lead")).json()
    p = out / f["filename"]
    p.write_bytes(c.get(f["url"]).content)
    dx = check_dxf(str(p))
    outer = max((q for q in dx["perimeters"] if q["closed"]), key=lambda q: q["area_mm2"])
    bx, by = outer["bbox"][2] - outer["bbox"][0], outer["bbox"][3] - outer["bbox"][1]
    ex, ey = rev["flat"]["blank_size_mm"]
    measured = [{"label": "blank X (from DXF)", "expected_mm": round(ex, 3), "measured_mm": round(bx, 3)},
                {"label": "blank Y (from DXF)", "expected_mm": round(ey, 3), "measured_mm": round(by, 3)}]
    ok_import = dx["insunits"] == 4 and abs(bx - ex) < 0.01 and abs(by - ey) < 0.01 and dx["duplicate_circles"] == 0
    r1 = c.post(f"/api/releases/{rel['id']}/checks", json={"kind": "drawing_verified", "result": "pass", "notes": "SYNTHETIC dry run"}, headers=H("shop-lead"))
    r2 = c.post(f"/api/releases/{rel['id']}/checks", json={"kind": "cut_import", "result": "pass" if ok_import else "fail",
                                                         "tool": "independent DXF reader (stand-in; waterjet CAM not available)", "measured": measured,
                                                         "notes": f"$INSUNITS={dx['insunits']}, {len(dx['circles'])} holes, {dx['duplicate_circles']} duplicate circles"},
                headers=H("shop-lead"))
    d.check("drawing and cut-import checks recorded against the released packet", r1.status_code == 201 and r2.status_code == 201 and ok_import,
            blank=[round(bx, 3), round(by, 3)])

    # 5. Marker on the machine, then a return visit by a technician who did not take the measurements.
    c.put(f"/api/jobs/{jid}/markers/M1", json=MARKER, headers=H("tech"))
    common = ["align", "--api", base, "--job", jid]
    a, _ = d.phone(*common, "--token", "dev-tech", "--device", "phone-A", "--seed", "11")
    b, _ = d.phone(*common, "--token", "dev-tech2", "--device", "phone-B", "--seed", "23")
    d.check("second technician (did not capture) loads the released revision and verifies the overlay unaided",
            b.get("server", {}).get("status") == "VERIFIED" and b["revision"]["id"] == rev["id"], tech2_max_mm=b.get("max_error_mm") and round(b["max_error_mm"], 2))

    # 6. Fit result (synthetic: nothing was installed).
    r = c.post(f"/api/jobs/{jid}/fit-corrections", json={"release_id": rel["id"], "action": "none", "notes": "SYNTHETIC dry run: no physical install"}, headers=H("tech2"))
    d.check("fit result recorded", r.status_code == 201)

    # 7. Pilot report.
    rep = c.get(f"/api/jobs/{jid}/pilot-report", headers=H("shop-lead")).json()
    crit = {x["item"]: x["met"] for x in rep["criteria"]}
    auth_item = "Lawless authorization on file (capture and release)"
    d.check("report: every pilot criterion is exercised; only the Lawless authorization stays open (synthetic)",
            not crit[auth_item] and all(v for k, v in crit.items() if k != auth_item), open=[k for k, v in crit.items() if not v])
    d.check("report: typed and voice-assisted entry compared", set(rep["entry_comparison"]) == {"typed", "voice_assisted"})
    d.check("report: measure-to-packet time measured", rep["timeline"]["measure_to_packet_minutes"] is not None,
            minutes=rep["timeline"]["measure_to_packet_minutes"])

    res = ROOT / "docs/results"
    passed = sum(s["passed"] for s in d.steps)
    (res / "m6-dryrun-report.json").write_text(json.dumps({"kind": "SYNTHETIC DRY RUN", "ran_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                                                            "passed": passed, "total": len(d.steps), "steps": d.steps, "report": rep}, indent=2, default=str))
    (res / "m6-dryrun-report.md").write_text(render_md(rep, d.steps))
    print(f"\n{passed}/{len(d.steps)} dry-run checks passed -> docs/results/m6-dryrun-report.md")
    return 0 if passed == len(d.steps) else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
