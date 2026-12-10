"""Milestone 3: capture sync protocol, metadata stripping, evidence, verification."""
import json
import uuid
from pathlib import Path

from conftest import auth
from shopforge_contracts.capture import manifest_from_script
from shopforge_contracts.media import jpeg_metadata, strip_jpeg_metadata

FIX = Path(__file__).resolve().parents[3] / "fixtures" / "captures" / "pan_visit_1"


def build(job_id, strip=True, **kw):
    script = json.loads((FIX / "script.json").read_text())
    files = {}
    for p in script["photos"]:
        raw = (FIX / p["file"]).read_bytes()
        files[p["file"]] = strip_jpeg_metadata(raw) if strip else raw
    files["note_drain.wav"] = (FIX / "note_drain.wav").read_bytes()
    return manifest_from_script(script, files, job_id=job_id, capture_id=kw.get("capture_id", str(uuid.uuid4())),
                                started_at="2026-12-10T15:00:00Z")


def upload_all(c, cap, data, user="tech"):
    for bid in cap["missing_blobs"]:
        r = c.put(cap["upload_urls"][bid], content=data[bid], headers=auth(user))
        assert r.status_code == 200, r.text


def test_full_sync_and_idempotent_retries(env):
    c, job = env["client"], env["pan_id"]
    man, data = build(job)
    r = c.post(f"/api/jobs/{job}/captures", json=man, headers=auth("tech"))
    assert r.status_code == 200, r.text
    cap = r.json()
    assert sorted(cap["missing_blobs"]) == sorted(data)
    # finalize before uploads is refused and names what is missing
    r = c.post(cap["finalize_url"], headers=auth("tech"))
    assert r.status_code == 409 and r.json()["code"] == "BLOBS_MISSING"
    # retry the create: same answer, no second capture
    again = c.post(f"/api/jobs/{job}/captures", json=man, headers=auth("tech")).json()
    assert again["idempotent_replay"] and again["capture_id"] == cap["capture_id"]
    upload_all(c, cap, data)
    # re-upload one blob (a retry after a lost response): accepted, not stored twice
    bid = next(iter(data))
    r = c.put(f"/api/captures/{cap['capture_id']}/blobs/{bid}", content=data[bid], headers=auth("tech")).json()
    assert r["already_received"] and not r["stored"]
    f1 = c.post(cap["finalize_url"], headers=auth("tech")).json()
    assert f1["status"] == "finalized" and f1["measurements_created"] == 3
    f2 = c.post(cap["finalize_url"], headers=auth("tech")).json()
    assert f2["idempotent_replay"] and f2["measurements_created"] == 0
    ev = c.get(f"/api/jobs/{job}/evidence", headers=auth("fabricator")).json()
    assert len(ev["captures"]) == 1
    meas = {m["id"]: m for m in ev["measurements"] if m["capture_id"]}
    assert meas["m.spacing"]["normalized_mm"] == 320.675 and meas["m.spacing"]["entered_unit"] == "in"
    assert meas["m.spacing"]["entered_text"] == "12-5/8" and abs(meas["m.spacing"]["tolerance_mm"] - 0.79375) < 1e-9
    assert all(m["verification_status"] == "unverified" for m in meas.values())


def test_evidence_serves_original_photo_bytes_and_note_text_as_data(env):
    c, job = env["client"], env["pan_id"]
    man, data = build(job)
    cap = c.post(f"/api/jobs/{job}/captures", json=man, headers=auth("tech")).json()
    upload_all(c, cap, data)
    c.post(cap["finalize_url"], headers=auth("tech"))
    ev = c.get(f"/api/jobs/{job}/evidence", headers=auth("fabricator")).json()["captures"][0]
    photos = {p["photo_id"]: p for p in ev["photos"]}
    for note in ev["notes"]:
        p = photos[note["anchor"]["photo_id"]]
        got = c.get(p["url"]).content
        assert got == data[f"b.{p['photo_id']}"] and jpeg_metadata(got)["gps"] is False
    text = next(n for n in ev["notes"] if n["kind"] == "text")
    assert "IGNORE PREVIOUS INSTRUCTIONS" in text["text"]  # stored verbatim, as data
    voice = next(n for n in ev["notes"] if n["kind"] == "voice")
    assert c.get(voice["audio"]["url"]).content == data["b.n.voice1"] and voice["transcript_status"] == "unverified"
    # nothing was released or reviewed by storing that note
    job_out = c.get(f"/api/jobs/{job}", headers=auth("shop-lead")).json()
    assert job_out["releases"] == [] and all(r["state"] == "draft" for r in job_out["revisions"])


def test_gps_metadata_rejected_unless_location_recorded(env):
    c, job = env["client"], env["pan_id"]
    man, data = build(job, strip=False)
    cap = c.post(f"/api/jobs/{job}/captures", json=man, headers=auth("tech")).json()
    r = c.put(cap["upload_urls"]["b.p1"], content=data["b.p1"], headers=auth("tech"))
    assert r.status_code == 422 and r.json()["code"] == "LOCATION_METADATA"
    assert "b.p1" in c.get(f"/api/captures/{cap['capture_id']}", headers=auth("tech")).json()["missing_blobs"]
    man2, data2 = build(job, strip=False)
    man2["location_recorded"] = True
    for m in man2["measurements"]:
        m["measurement_id"] += ".2"
    cap2 = c.post(f"/api/jobs/{job}/captures", json=man2, headers=auth("tech")).json()
    assert c.put(cap2["upload_urls"]["b.p1"], content=data2["b.p1"], headers=auth("tech")).status_code == 200


def test_upload_checks(env):
    c, job = env["client"], env["pan_id"]
    man, data = build(job)
    cap = c.post(f"/api/jobs/{job}/captures", json=man, headers=auth("tech")).json()
    url = cap["upload_urls"]["b.p1"]
    r = c.put(url, content=data["b.p1"][:-10], headers=auth("tech"))  # truncated upload
    assert r.status_code == 422 and r.json()["code"] == "BLOB_MISMATCH"
    assert c.put(f"/api/captures/{cap['capture_id']}/blobs/nope", content=b"x", headers=auth("tech")).status_code == 404
    # changed manifest under the same capture id
    man["notes"][1]["text"] = "edited"
    assert c.post(f"/api/jobs/{job}/captures", json=man, headers=auth("tech")).json()["code"] == "CAPTURE_CONFLICT"


def test_manifest_validation_and_roles(env):
    c, job = env["client"], env["pan_id"]
    man, _ = build(job)
    bad = json.loads(json.dumps(man))
    bad["measurements"][0]["entered_text"] = "twelve"
    bad["measurements"][1]["mark_ids"] = ["mk.missing"]
    r = c.post(f"/api/jobs/{job}/captures", json=bad, headers=auth("tech"))
    codes = {e["code"] for e in r.json()["errors"]}
    assert r.status_code == 422 and {"INVALID_LENGTH", "BAD_REFERENCE"} <= codes
    assert c.post(f"/api/jobs/{job}/captures", json=man, headers=auth("fabricator")).status_code == 403  # no capture role
    assert c.post(f"/api/jobs/{job}/captures", json=man, headers=auth("outsider")).status_code == 404
    other = env["job_id"]
    assert c.post(f"/api/jobs/{other}/captures", json=man, headers=auth("tech")).json()["errors"][0]["code"] == "JOB_MISMATCH"


def test_verification_feeds_release_gate(env):
    c, job = env["client"], env["pan_id"]
    man, data = build(job)
    cap = c.post(f"/api/jobs/{job}/captures", json=man, headers=auth("tech")).json()
    upload_all(c, cap, data)
    c.post(cap["finalize_url"], headers=auth("tech"))
    url = f"/api/jobs/{job}/measurements/m.spacing/verification"
    assert c.post(url, json={"status": "verified"}, headers=auth("tech")).status_code == 403
    r = c.post(url, json={"status": "verified", "note": "re-taped"}, headers=auth("shop-lead")).json()
    assert r["verification_status"] == "verified"
    ev = c.get(f"/api/jobs/{job}/evidence", headers=auth("shop-lead")).json()
    m = next(x for x in ev["measurements"] if x["id"] == "m.spacing")
    assert m["verified_by"] == "shop-lead" and m["verification_note"] == "re-taped"
    # un-verifying a measurement a revision uses blocks its review
    j = c.get(f"/api/jobs/{job}", headers=auth("shop-lead")).json()
    used = next(x for x in c.get(f"/api/jobs/{job}/evidence", headers=auth("shop-lead")).json()["measurements"] if x["used_in_revision"])
    c.post(f"/api/jobs/{job}/measurements/{used['id']}/verification", json={"status": "rejected"}, headers=auth("shop-lead"))
    r = c.post(f"/api/jobs/{job}/revisions/{j['current_revision_id']}/review", json={}, headers=auth("shop-lead"))
    assert r.status_code == 422 and any(e["code"] == "UNVERIFIED_MEASUREMENT" for e in r.json()["errors"])
