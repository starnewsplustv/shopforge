"""Milestone 6 prep: pilot authorization gate, release checks, fit corrections, entry methods, pilot report."""
import json
import uuid
from pathlib import Path

from conftest import auth
from test_captures import build, upload_all
from test_release import cur, release, review

ROOT = Path(__file__).resolve().parents[3]


def real_plate_job(env):
    """A non-synthetic job, as a real Lawless job would be (shop-lead creates it)."""
    c = env["client"]
    d = ROOT / "fixtures/conveyor/plate_300x140"
    r = c.post("/api/jobs", json={"shop_id": "lawless", "site_id": "site-1", "asset_label": "pilot plate",
                                  "part_definition": json.loads((d / "part_definition.json").read_text()),
                                  "measurements": json.loads((d / "measurements.json").read_text()),
                                  "members": [{"user_id": "tech", "roles": ["view", "capture"]}]}, headers=auth("shop-lead"))
    assert r.status_code == 201, r.text
    env["drain"]()
    return r.json()["job_id"]


def test_real_job_needs_authorization_for_capture_and_release(env):
    c = env["client"]
    job = real_plate_job(env)
    man, data = build(job)
    r = c.post(f"/api/jobs/{job}/captures", json=man, headers=auth("tech"))
    assert r.status_code == 403 and r.json()["code"] == "PILOT_NOT_AUTHORIZED" and r.json()["scope"] == "capture"

    _, rev = cur(c, job)
    assert review(c, job, rev).status_code == 201
    r = c.post(f"/api/revisions/{rev['id']}/releases", json={"request_key": "k"}, headers=auth("shop-lead"))
    assert r.status_code == 403 and r.json()["scope"] == "release"

    body = {"authorized_by_name": "Owner, Lawless Welding", "document_ref": "signed pilot letter 2027-01", "scopes": ["capture"]}
    assert c.post(f"/api/jobs/{job}/pilot-authorizations", json=body, headers=auth("tech")).status_code == 403     # release role only
    assert c.post(f"/api/jobs/{job}/pilot-authorizations", json={**body, "scopes": ["everything"]}, headers=auth("shop-lead")).status_code == 422
    a = c.post(f"/api/jobs/{job}/pilot-authorizations", json=body, headers=auth("shop-lead"))
    assert a.status_code == 201 and a.json()["active_scopes"] == ["capture"]
    assert c.post(f"/api/jobs/{job}/captures", json=man, headers=auth("tech")).status_code == 200
    # capture scope does not cover release
    assert c.post(f"/api/revisions/{rev['id']}/releases", json={"request_key": "k"}, headers=auth("shop-lead")).status_code == 403
    c.post(f"/api/jobs/{job}/pilot-authorizations", json={**body, "scopes": ["release"]}, headers=auth("shop-lead"))
    r, rel = release(env, rev, "k")
    assert r.status_code == 202 and rel["status"] == "published"

    # revoking stops new captures; expired authorizations do not count
    c.post(f"/api/jobs/{job}/pilot-authorizations/{a.json()['authorization_id']}/revoke", headers=auth("shop-lead"))
    man2, _ = build(job)
    assert c.post(f"/api/jobs/{job}/captures", json=man2, headers=auth("tech")).status_code == 403
    c.post(f"/api/jobs/{job}/pilot-authorizations", json={**body, "expires_on": "2020-01-01"}, headers=auth("shop-lead"))
    assert c.post(f"/api/jobs/{job}/captures", json=man2, headers=auth("tech")).status_code == 403


def test_external_model_needs_scope_on_real_job(env, monkeypatch):
    c = env["client"]
    job = real_plate_job(env)
    c.post(f"/api/jobs/{job}/pilot-authorizations", json={"authorized_by_name": "x", "document_ref": "y", "scopes": ["capture", "release"]},
           headers=auth("shop-lead"))
    _, rev = cur(c, job)
    body = {"text": "make it 360 mm wide, keep the left edge", "base_revision_id": rev["id"]}
    assert c.post(f"/api/jobs/{job}/prompt", json=body, headers=auth("shop-lead")).status_code == 200   # offline parser: no data leaves
    monkeypatch.setenv("SHOPFORGE_PROMPT_PROVIDER", "anthropic")
    r = c.post(f"/api/jobs/{job}/prompt", json=body, headers=auth("shop-lead"))
    assert r.status_code == 403 and r.json()["scope"] == "external_model"


def test_synthetic_dry_run_report(env):
    c, job = env["client"], env["pan_id"]
    rep = c.get(f"/api/jobs/{job}/pilot-report", headers=auth("tech")).json()
    assert rep["job"]["kind"] == "SYNTHETIC DRY RUN" and not any(x["met"] for x in rep["criteria"])

    man, data = build(job)
    cap = c.post(f"/api/jobs/{job}/captures", json=man, headers=auth("tech")).json()   # synthetic: no authorization needed
    upload_all(c, cap, data)
    assert c.post(cap["finalize_url"], headers=auth("tech")).status_code == 200
    for m in man["measurements"]:
        c.post(f"/api/jobs/{job}/measurements/{m['measurement_id']}/verification", json={"status": "verified"}, headers=auth("shop-lead"))
    _, rev = cur(c, job)
    review(c, job, rev)
    _, rel = release(env, rev, "pilot-dry")

    # release checks
    rc = {"kind": "cut_import", "result": "pass", "tool": "waterjet CAM (dry run)",
          "measured": [{"label": "blank X", "expected_mm": 493.048, "measured_mm": 493.0}]}
    assert c.post(f"/api/releases/{rel['id']}/checks", json=rc, headers=auth("tech")).status_code == 403
    r = c.post(f"/api/releases/{rel['id']}/checks", json=rc, headers=auth("shop-lead"))
    assert r.status_code == 201 and r.json()["measured"][0]["diff_mm"] == -0.048
    c.post(f"/api/releases/{rel['id']}/checks", json={"kind": "drawing_verified", "result": "pass"}, headers=auth("shop-lead"))

    # fit corrections
    assert c.post(f"/api/jobs/{job}/fit-corrections", json={"release_id": rel["id"], "action": "none", "delta_mm": 1}, headers=auth("tech")).status_code == 422
    assert c.post(f"/api/jobs/{job}/fit-corrections", json={"release_id": rel["id"], "action": "redrill", "feature_id": "nope"}, headers=auth("tech")).status_code == 422
    assert c.post(f"/api/jobs/{job}/fit-corrections", json={"release_id": rel["id"], "action": "shim", "delta_mm": 1.5}, headers=auth("fabricator")).status_code == 403
    r = c.post(f"/api/jobs/{job}/fit-corrections", json={"release_id": rel["id"], "action": "shim", "feature_id": "base", "delta_mm": 1.5,
                                                        "notes": "1.5 mm shim under left foot"}, headers=auth("tech"))
    assert r.status_code == 201, r.text

    rep = c.get(f"/api/jobs/{job}/pilot-report", headers=auth("tech")).json()
    crit = {x["item"]: x for x in rep["criteria"]}
    assert not crit["Lawless authorization on file (capture and release)"]["met"]            # synthetic never counts as the pilot
    for item in ("Field capture synced", "Field measurements verified by the shop lead", "Pan packet released", "Shop lead verified the drawing",
                 "DXF imported into the cutting software", "Typed and voice-assisted entry both used", "Fit result recorded (corrections or a clean fit)",
                 "Measure-to-packet time measured"):
        assert crit[item]["met"], item
    assert not crit["Second technician verified the overlay"]["met"]
    e = rep["entry_comparison"]
    assert e["voice_assisted"]["values"] == 1 and e["typed"]["values"] == 2 and e["voice_assisted"]["median_edits_before_confirm"] == 1
    assert rep["timeline"]["measure_to_packet_minutes"] is not None and rep["fit_corrections"][0]["action"] == "shim"
    assert c.get(f"/api/jobs/{job}/pilot-report", headers=auth("outsider")).status_code == 404
