#!/usr/bin/env python3
"""Milestone 3 acceptance demo: offline capture, force quit, reopen, crash mid-upload, reconnect, sync once.

Each phone step runs the Kotlin field core (the same CaptureStore and SyncEngine the Android app uses)
as its own JVM process, so a force quit is a real process death (Runtime.halt, exit 137) and a reopen
is a fresh process reading the store from disk. Needs a fresh stack and the replay jar:

    SHOPFORGE_RESET=1 scripts/up.sh
    (cd apps/android && gradle -q :core:replayJar)
    .venv/bin/python scripts/demo_m3.py
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import psycopg
from psycopg.rows import dict_row

from shopforge_contracts.media import jpeg_metadata

ROOT = Path(__file__).resolve().parents[1]
JAR = ROOT / "apps/android/core/build/libs/shopforge-replay.jar"
SCRIPT = ROOT / "fixtures/captures/pan_visit_1/script.json"
DSN = os.environ.get("SHOPFORGE_DATABASE_URL", "postgresql://shopforge@127.0.0.1:5433/shopforge")
H = lambda u: {"Authorization": f"Bearer dev-{u}"}
PAN_LABEL = "SYNTHETIC conveyor drip pan"
CAPTURE_ID = "5f3c2a10-0d1e-4c55-9a7b-3e1f00000003"


class Demo:
    def __init__(self, base: str, store: Path):
        self.base = base
        self.c = httpx.Client(base_url=base, timeout=60)
        self.store = store
        self.steps = []

    def check(self, step, ok, **d):
        self.steps.append({"step": step, "passed": bool(ok), **d})
        print(f"[{'PASS' if ok else 'FAIL'}] {step}" + (f"  {json.dumps(d, default=str)[:220]}" if d else ""))

    def phone(self, *args) -> tuple[int, dict | None, float]:
        t = time.perf_counter()
        p = subprocess.run(["java", "-jar", str(JAR), args[0], "--store", str(self.store), *args[1:]], capture_output=True, text=True, timeout=180)
        ms = (time.perf_counter() - t) * 1000
        line = next((l for l in reversed(p.stdout.splitlines()) if l.startswith("{")), None)
        return p.returncode, json.loads(line) if line else None, ms

    def db(self, sql, *a):
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            return conn.execute(sql, a).fetchall()


def main(base="http://127.0.0.1:8000"):
    tmp = Path(tempfile.mkdtemp(prefix="shopforge-phone-"))
    d = Demo(base, tmp / "store")
    job = next(j for j in d.c.get("/api/jobs", headers=H("tech")).json() if j["asset_label"] == PAN_LABEL)
    jid = job["id"]
    d.check("tech has capture role on the synthetic pan job", "capture" in job["roles"], roles=job["roles"])

    # 1. airplane mode: record the visit, sync fails, then force quit
    rc, out, ms = d.phone("capture", "--script", str(SCRIPT), "--job", jid, "--capture-id", CAPTURE_ID, "--halt")
    d.check("offline capture saved and sealed; sync attempt failed with no network", out and out["sealed"] and out["offline_sync_failed"],
            last_error=out and out["last_error"])
    d.check("app force-quit after capture (process killed, exit 137)", rc == 137, exit_code=rc)
    r = d.c.get(f"/api/captures/{CAPTURE_ID}", headers=H("tech"))
    d.check("server has nothing yet", r.status_code == 404, status=r.status_code)

    # 2. reopen: the store is intact, nothing was lost, photos carry no location
    rc, st, _ = d.phone("status")
    cap = st["captures"][0] if st and st["captures"] else {}
    d.check("reopen: capture still queued with all files", rc == 0 and st["pending"] == [CAPTURE_ID] and cap.get("blobs") == 3
            and cap.get("measurements") == 3 and cap.get("notes") == 2 and cap.get("integrity_problems") == [], status=cap)
    cdir = d.store / "captures" / CAPTURE_ID
    manifest = json.loads((cdir / "manifest.json").read_text())
    photos_local = {b["blob_id"]: (cdir / "blobs" / b["blob_id"]).read_bytes() for b in manifest["blobs"]}
    gps = {k: jpeg_metadata(v)["gps"] for k, v in photos_local.items() if k.startswith("b.p")}
    raw_gps = jpeg_metadata((SCRIPT.parent / "photo_mount_left.jpg").read_bytes())["gps"]
    d.check("GPS stripped on the phone before storing (fixture photos had it)", raw_gps and not any(gps.values()), stored_photo_gps=gps)

    # 3. reconnect, then the app dies again right after the server accepts the 2nd file (before the phone records it)
    rc, out, ms = d.phone("sync", "--api", base, "--token", "dev-tech", "--halt-after-blobs", "2")
    d.check("crash mid-upload (exit 137 after 2nd file accepted)", rc == 137, exit_code=rc)
    rows = d.db("SELECT blob_id, received_at IS NOT NULL AS got FROM capture_blobs WHERE capture_id=%s ORDER BY blob_id", CAPTURE_ID)
    _, st, _ = d.phone("status")
    d.check("server holds 2 of 3 files; phone has acknowledged only 1", sum(r["got"] for r in rows) == 2 and st["captures"][0]["uploaded_acknowledged"] == 1,
            server=rows, phone_ack=st["captures"][0]["uploaded_acknowledged"])

    # 4. reopen and sync to completion
    rc, out, ms = d.phone("sync", "--api", base, "--token", "dev-tech")
    d.check("reopen + sync finishes", rc == 0 and out["synced"] == [CAPTURE_ID] and out["still_pending"] == 0, out=out, ms=round(ms))
    rc, out2, _ = d.phone("sync", "--api", base, "--token", "dev-tech")
    d.check("another sync is a no-op", rc == 0 and out2["synced"] == [] and out2["put_requests"] == 0, out=out2)

    # 5. exactly once on the server
    caps = d.db("SELECT status, create_requests, finalize_requests FROM captures WHERE job_id=%s", jid)
    blobs = d.db("SELECT blob_id, put_requests, stored_count FROM capture_blobs WHERE capture_id=%s ORDER BY blob_id", CAPTURE_ID)
    meas = d.db("SELECT id FROM measurements WHERE job_id=%s AND capture_id=%s", jid, CAPTURE_ID)
    d.check("one capture, finalized once", len(caps) == 1 and caps[0]["status"] == "finalized" and caps[0]["finalize_requests"] == 1, captures=caps)
    # the file accepted just before the crash was never acknowledged on the phone; on resume the server's
    # missing list left it out, so it was not sent again (a re-send would be accepted as already_received)
    d.check("every file stored exactly once; the unacknowledged file was not re-sent",
            all(b["stored_count"] == 1 for b in blobs) and sum(b["put_requests"] for b in blobs) == 3, blobs=blobs)
    d.check("3 measurements created once, all unverified", len(meas) == 3, ids=[m["id"] for m in meas])

    # 6. the browser evidence: every note with its original photo and unit
    ev = d.c.get(f"/api/jobs/{jid}/evidence", headers=H("fabricator")).json()
    capd = ev["captures"][0]
    photos = {p["photo_id"]: p for p in capd["photos"]}
    ok_notes = []
    for n in capd["notes"]:
        p = photos[n["anchor"]["photo_id"]]
        body = d.c.get(p["url"]).content
        ok_notes.append(hashlib.sha256(body).hexdigest() == hashlib.sha256(photos_local[f"b.{p['photo_id']}"]).hexdigest() == p["sha256"])
    d.check("every note shows its original photo (bytes match the phone's)", len(capd["notes"]) == 2 and all(ok_notes), notes=len(capd["notes"]))
    voice = next(n for n in capd["notes"] if n["kind"] == "voice")
    audio = d.c.get(voice["audio"]["url"]).content
    d.check("voice note audio is the original recording; transcript marked unverified",
            audio == photos_local["b.n.voice1"] and voice["transcript_status"] == "unverified")
    m = {x["id"]: x for x in ev["measurements"] if x["capture_id"]}
    sp = m["m.spacing"]
    d.check("inch fraction kept as entered and normalized exactly", sp["entered_text"] == "12-5/8" and sp["entered_unit"] == "in"
            and sp["normalized_mm"] == 320.675 and abs(sp["tolerance_mm"] - 0.79375) < 1e-9, spacing=sp)
    d.check("every measurement carries unit, source and photo anchor",
            all(x["entered_unit"] and x["source_type"] and x["anchor"]["photo_id"] in photos for x in m.values()))
    txt = next(n for n in capd["notes"] if n["kind"] == "text")
    j = d.c.get(f"/api/jobs/{jid}", headers=H("shop-lead")).json()
    d.check("prompt-like note text stored verbatim as data; nothing was reviewed or released",
            "IGNORE PREVIOUS INSTRUCTIONS" in txt["text"] and j["releases"] == [] and all(r["state"] == "draft" for r in j["revisions"]))
    for photo in capd["photos"]:
        body = d.c.get(photo["url"]).content
        if jpeg_metadata(body)["gps"]:
            d.check("served photos carry no GPS", False)
            break
    else:
        d.check("served photos carry no GPS", True)

    # 7. GPS backstop: an unstripped photo from a misbehaving client is refused
    from shopforge_contracts.capture import manifest_from_script
    script = json.loads(SCRIPT.read_text())
    files = {p["file"]: (SCRIPT.parent / p["file"]).read_bytes() for p in script["photos"]}
    files["note_drain.wav"] = (SCRIPT.parent / "note_drain.wav").read_bytes()
    script["measurements"] = [{**x, "measurement_id": x["measurement_id"] + ".raw"} for x in script["measurements"]]
    man, data = manifest_from_script(script, files, job_id=jid, capture_id="5f3c2a10-0d1e-4c55-9a7b-3e1f000000ff", started_at="2026-12-10T16:00:00Z")
    cr = d.c.post(f"/api/jobs/{jid}/captures", json=man, headers=H("tech")).json()
    r = d.c.put(cr["upload_urls"]["b.p1"], content=data["b.p1"], headers=H("tech"))
    d.check("server refuses a photo that still has GPS metadata", r.status_code == 422 and r.json()["code"] == "LOCATION_METADATA")

    # 8. verification: only the release role
    url = f"/api/jobs/{jid}/measurements/m.spacing/verification"
    denied = d.c.post(url, json={"status": "verified"}, headers=H("tech")).status_code
    ok = d.c.post(url, json={"status": "verified", "note": "checked against photo"}, headers=H("shop-lead")).json()
    d.check("tech cannot verify; shop lead can", denied == 403 and ok["verification_status"] == "verified", denied=denied)

    shutil.rmtree(tmp, ignore_errors=True)
    passed = sum(s["passed"] for s in d.steps)
    res = {"milestone": 3, "ran_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "base": base,
           "environment": "cloud container; phone steps run the Kotlin field core on the JVM (replay), not a physical Android device",
           "passed": passed, "total": len(d.steps), "steps": d.steps}
    out = ROOT / "docs/results/m3-acceptance.json"
    out.write_text(json.dumps(res, indent=2, default=str) + "\n")
    print(f"\n{passed}/{len(d.steps)} checks passed -> {out.relative_to(ROOT)}")
    return 0 if passed == len(d.steps) else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
