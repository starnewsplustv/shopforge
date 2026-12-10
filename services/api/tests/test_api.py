import time

import psycopg
import pytest

from conftest import DSN, auth

RESIZE = lambda size, unit="mm", axis="x", edge="-x": {"op": "resize_base", "feature_id": "base", "axis": axis, "size": {"value": size, "unit": unit}, "fixed_edge": edge}


def current(c, job, user="fabricator"):
    j = c.get(f"/api/jobs/{job}", headers=auth(user)).json()
    return c.get(f"/api/jobs/{job}/revisions/{j['current_revision_id']}", headers=auth(user)).json()


def preview(env, ops, user="fabricator", base=None):
    c, job = env["client"], env["job_id"]
    base = base or current(c, job)["id"]
    r = c.post(f"/api/jobs/{job}/previews", json={"base_revision_id": base, "operations": ops}, headers=auth(user))
    env["drain"]()
    return r, (c.get(f"/api/previews/{r.json()['id']}", headers=auth(user)).json() if r.status_code == 201 else None)


def test_seed_revision(env):
    r1 = current(env["client"], env["job_id"])
    assert r1["number"] == 1 and r1["build_status"] == "succeeded"
    assert set(r1["artifacts"]) == {"step", "dxf", "glb", "selection_map"}
    assert all(c["passed"] for c in r1["checks"]) and all(l["held"] for l in r1["lock_report"])
    assert r1["measurement_ids"] == ["meas.hole.ll.x", "meas.hole.ll.y", "meas.hole.spacing.x", "meas.hole.spacing.y"]


def test_preview_apply_and_artifacts_bound_to_revision(env):
    c, job = env["client"], env["job_id"]
    r, p = preview(env, [RESIZE(360)])
    assert r.status_code == 201 and p["status"] == "succeeded"
    assert p["dimension_changes"] == [{"feature_id": "base", "field": "width_mm", "before_mm": 300, "after_mm": 360}]
    a = c.post(f"/api/previews/{p['id']}/apply", headers=auth("fabricator"))
    assert a.status_code == 201
    rev = a.json()["revision"]
    assert rev["number"] == 2 and rev["preview_id"] == p["id"]
    assert {k: v["sha256"] for k, v in rev["artifacts"].items()} == {k: v["sha256"] for k, v in p["artifacts"].items()}  # same build for mesh and exports
    u = c.get(f"/api/jobs/{job}/revisions/{rev['id']}/files/step", headers=auth("tech")).json()
    assert u["filename"] == "conveyor-pan-mount-plate-r2-draft.step"
    body = c.get(u["url"]).content
    assert body.startswith(b"ISO-10303-21;") and b"conveyor-pan-mount-plate r2 draft" in body
    # replaying apply is idempotent
    again = c.post(f"/api/previews/{p['id']}/apply", headers=auth("fabricator")).json()
    assert again["idempotent_replay"] and again["revision"]["id"] == rev["id"]


def test_shrink_270_rejected_and_not_queued(env):
    r, p = preview(env, [RESIZE(270)])
    assert p["status"] == "rejected"
    assert {e["feature_id"] for e in p["errors"] if e["code"] == "HOLE_OUTSIDE_BOUNDARY"} == {"hole.lr", "hole.ur"}
    assert env["client"].post(f"/api/previews/{p['id']}/apply", headers=auth("fabricator")).status_code == 422
    assert current(env["client"], env["job_id"])["number"] == 1


def test_inch_entry_normalized(env):
    _, p = preview(env, [RESIZE(6, "in", "y", "-y")])
    assert p["status"] == "succeeded"
    assert p["normalized_inputs"] == [{"operation_index": 0, "field": "size", "entered": {"value": 6, "unit": "in"}, "normalized_mm": 152.4}]
    assert p["proposed_definition"]["features"][0]["height_mm"] == 152.4


def test_conflicting_apply_leaves_current_intact(env):
    c = env["client"]
    _, pa = preview(env, [RESIZE(360)])
    _, pb = preview(env, [RESIZE(150, axis="y", edge="-y")], user="shop-lead")
    assert pa["base_revision_id"] == pb["base_revision_id"]
    assert c.post(f"/api/previews/{pa['id']}/apply", headers=auth("fabricator")).status_code == 201
    before = current(c, env["job_id"])
    r = c.post(f"/api/previews/{pb['id']}/apply", headers=auth("shop-lead"))
    assert r.status_code == 409 and r.json()["code"] == "STALE_PREVIEW"
    assert r.json()["current_revision"]["number"] == 2 and r.json()["proposed_operations"] == pb["operations"]
    after = current(c, env["job_id"])
    assert after == before
    # a new preview against the stale base is refused up front
    r2 = c.post(f"/api/jobs/{env['job_id']}/previews", json={"base_revision_id": pb["base_revision_id"], "operations": [RESIZE(150, axis="y", edge="-y")]}, headers=auth("shop-lead"))
    assert r2.status_code == 409 and r2.json()["code"] == "STALE_BASE"


def test_apply_before_rebuild_finishes(env):
    c, job = env["client"], env["job_id"]
    base = current(c, job)["id"]
    p = c.post(f"/api/jobs/{job}/previews", json={"base_revision_id": base, "operations": [RESIZE(320)]}, headers=auth("fabricator")).json()
    assert p["status"] == "queued"
    r = c.post(f"/api/previews/{p['id']}/apply", headers=auth("fabricator"))
    assert r.status_code == 409 and r.json()["code"] == "PREVIEW_NOT_READY"


def test_access_control(env):
    c, job = env["client"], env["job_id"]
    rev = current(c, job)
    assert c.get(f"/api/jobs/{job}").status_code == 401
    assert c.get(f"/api/jobs/{job}", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert c.get(f"/api/jobs/{job}", headers=auth("outsider")).status_code == 404
    assert c.get(f"/api/jobs/{job}/revisions/{rev['id']}/files/step", headers=auth("outsider")).status_code == 404
    assert c.get("/api/jobs", headers=auth("outsider")).json() == []
    r = c.post(f"/api/jobs/{job}/previews", json={"base_revision_id": rev["id"], "operations": [RESIZE(360)]}, headers=auth("tech"))
    assert r.status_code == 403
    _, p = preview(env, [RESIZE(360)])
    assert c.get(f"/api/previews/{p['id']}", headers=auth("outsider")).status_code == 404
    assert c.post(f"/api/previews/{p['id']}/apply", headers=auth("tech")).status_code == 403


def test_signed_urls_expire_and_resist_tampering(env, monkeypatch):
    c, job = env["client"], env["job_id"]
    rev = current(c, job)
    u = c.get(f"/api/jobs/{job}/revisions/{rev['id']}/files/dxf", headers=auth("fabricator")).json()
    assert c.get(u["url"]).status_code == 200
    tampered = u["url"][:-3] + ("AAA" if not u["url"].endswith("AAA") else "BBB")
    assert c.get(tampered).status_code == 403
    import shopforge_api.auth as a
    real = time.time
    monkeypatch.setattr(a.time, "time", lambda: real() + 3600)
    assert c.get(u["url"]).status_code == 403


def test_invalid_operation_schema(env):
    c, job = env["client"], env["job_id"]
    rev = current(c, job)
    r = c.post(f"/api/jobs/{job}/previews", json={"base_revision_id": rev["id"], "operations": [{"op": "resize_base", "feature_id": "base", "axis": "x", "size": {"value": 360, "unit": "mm"}}]}, headers=auth("fabricator"))
    assert r.status_code == 422 and r.json()["code"] == "INVALID_OPERATION"  # fixed_edge is required: no guessing the growth direction


def test_revisions_are_immutable_in_db(env):
    with psycopg.connect(DSN, autocommit=True) as conn:
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute("UPDATE revisions SET part_definition='{}'")
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute("DELETE FROM revisions")


def test_events_do_not_carry_operation_payloads(env):
    preview(env, [RESIZE(360)])
    with psycopg.connect(DSN, autocommit=True) as conn:
        rows = conn.execute("SELECT kind, detail::text FROM events").fetchall()
    assert rows and not any("360" in d and k == "preview_created" for k, d in rows)
