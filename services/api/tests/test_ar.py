"""Milestone 4: job marker, AR package, alignment-check log with server-derived status."""
import uuid

from conftest import auth
from shopforge_contracts.frames import rigid, to_col_major

MARKER = {"type": "apriltag_36h11", "size_mm": 120, "marker_from_job": to_col_major(rigid(rx_deg=90, t=(-200, -150, 0))),
          "placement_note": "bolted to the frame leg, left of the drain",
          "reference_points": [{"id": "R1", "label": "frame corner", "job_mm": [0, 0, 0]}, {"id": "R2", "label": "far leg bolt", "job_mm": [600, 0, 0]}]}


def check(rev, **kw):
    b = {"check_id": str(uuid.uuid4()), "revision_id": rev, "marker_id": "M1", "marker_version": 1, "mode": "marker", "tracking": "NORMAL",
         "sightings": 4, "drift_mm": 0.8, "drift_deg": 0.1, "residuals": [{"reference_id": "R1", "error_mm": 2.1}, {"reference_id": "R2", "error_mm": 3.4}],
         "device": {"id": "phone-a", "model": "Pixel test"}, "time_to_acquire_ms": 180}
    b.update(kw)
    return b


def test_marker_package_and_checks(env):
    c, job = env["client"], env["pan_id"]
    bad = {**MARKER, "marker_from_job": to_col_major([[1, 0, 0, 0], [0, -1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]])}  # mirror
    r = c.put(f"/api/jobs/{job}/markers/M1", json=bad, headers=auth("tech"))
    assert r.status_code == 422 and "rigid" in r.text
    assert c.put(f"/api/jobs/{job}/markers/M1", json=MARKER, headers=auth("fabricator")).status_code == 403
    m = c.put(f"/api/jobs/{job}/markers/M1", json=MARKER, headers=auth("tech")).json()
    assert m["version"] == 1 and m["residual_threshold_mm"] == 10
    pkg = c.get(f"/api/jobs/{job}/ar-package", headers=auth("tech")).json()
    assert pkg["revision"]["label"].endswith("(not a released packet)") and pkg["markers"][0]["marker_id"] == "M1"
    glb = c.get(pkg["glb"]["url"]).content
    assert glb[:4] == b"glTF"
    rev = pkg["revision"]["id"]
    ok = c.post(f"/api/jobs/{job}/alignment-checks", json=check(rev), headers=auth("tech")).json()
    assert ok["status"] == "VERIFIED" and ok["max_error_mm"] == 3.4
    # the phone cannot claim verified: the server derives status
    lying = check(rev, residuals=[{"reference_id": "R1", "error_mm": 14.0}], status="VERIFIED")
    r = c.post(f"/api/jobs/{job}/alignment-checks", json=lying, headers=auth("tech")).json()
    assert r["status"] == "UNVERIFIED" and r["client_status_overridden"] == "VERIFIED" and "R1 off by 14.0" in r["reasons"][0]
    assert c.post(f"/api/jobs/{job}/alignment-checks", json=check(rev, tracking="LIMITED"), headers=auth("tech")).json()["status"] == "UNVERIFIED"
    assert c.post(f"/api/jobs/{job}/alignment-checks", json=check(rev, sightings=1), headers=auth("tech")).json()["status"] == "UNVERIFIED"
    assert c.post(f"/api/jobs/{job}/alignment-checks", json=check(rev, mode="manual"), headers=auth("tech")).json()["status"] == "MANUAL"
    r = c.post(f"/api/jobs/{job}/alignment-checks", json=check(rev, residuals=[{"reference_id": "R9", "error_mm": 1}]), headers=auth("tech"))
    assert r.status_code == 422
    # idempotent retry
    again = check(rev); first = c.post(f"/api/jobs/{job}/alignment-checks", json=again, headers=auth("tech")).json()
    assert c.post(f"/api/jobs/{job}/alignment-checks", json=again, headers=auth("tech")).json()["idempotent_replay"]
    log = c.get(f"/api/jobs/{job}/alignment-checks", headers=auth("fabricator")).json()
    assert len(log["checks"]) == 6 and first["id"] in [x["id"] for x in log["checks"]]
    # re-setting the marker makes version 2; old checks keep version 1
    assert c.put(f"/api/jobs/{job}/markers/M1", json=MARKER, headers=auth("tech")).json()["version"] == 2
    assert c.get(f"/api/jobs/{job}/alignment-checks", headers=auth("tech")).json()["markers"][0]["version"] == 2
    assert c.get(f"/api/jobs/{job}/ar-package", headers=auth("outsider")).status_code == 404
