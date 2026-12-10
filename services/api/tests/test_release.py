import psycopg
import pytest

from conftest import DSN, auth


def cur(c, job, user="shop-lead"):
    j = c.get(f"/api/jobs/{job}", headers=auth(user)).json()
    return j, c.get(f"/api/jobs/{job}/revisions/{j['current_revision_id']}", headers=auth(user)).json()


def review(c, job, rev, user="shop-lead"):
    return c.post(f"/api/jobs/{job}/revisions/{rev['id']}/review", json={"notes": "dims, material, tooling checked"}, headers=auth(user))


def release(env, rev, key, user="shop-lead"):
    c = env["client"]
    r = c.post(f"/api/revisions/{rev['id']}/releases", json={"request_key": key}, headers=auth(user))
    env["drain"]()
    return r, (c.get(f"/api/releases/{r.json()['id']}", headers=auth(user)).json() if r.status_code == 202 else None)


def edit(env, job, ops, user="fabricator"):
    c = env["client"]
    _, rev = cur(c, job, user)
    p = c.post(f"/api/jobs/{job}/previews", json={"base_revision_id": rev["id"], "operations": ops}, headers=auth(user)).json()
    env["drain"]()
    p = c.get(f"/api/previews/{p['id']}", headers=auth(user)).json()
    assert p["status"] == "succeeded", p["errors"]
    a = c.post(f"/api/previews/{p['id']}/apply", headers=auth(user))
    assert a.status_code == 201
    return a.json()["revision"]


def test_pan_seed_has_flat(env):
    _, rev = cur(env["client"], env["pan_id"])
    assert rev["flat"]["blank_size_mm"] == [493.047786842, 343.047786842]
    assert all(c["passed"] for c in rev["checks"])


def test_release_requires_review_and_role(env):
    c, job = env["client"], env["pan_id"]
    _, rev = cur(c, job)
    r = c.post(f"/api/revisions/{rev['id']}/releases", json={"request_key": "k1"}, headers=auth("shop-lead"))
    assert r.status_code == 409 and r.json()["code"] == "NOT_REVIEWED"
    assert review(c, job, rev, "fabricator").status_code == 403       # drafting role cannot approve
    assert c.post(f"/api/revisions/{rev['id']}/releases", json={"request_key": "k1"}, headers=auth("fabricator")).status_code == 403
    assert review(c, job, rev, "outsider").status_code == 404


def test_full_release_packet(env):
    c, job = env["client"], env["pan_id"]
    _, rev = cur(c, job)
    rv = review(c, job, rev)
    assert rv.status_code == 201 and rv.json()["binding"]["bend_recipe"]["version"] == 1
    assert review(c, job, rev).status_code == 409   # already reviewed
    r, rel = release(env, rev, "release-1")
    assert r.status_code == 202 and rel["status"] == "published" and rel["current"]
    man = rel["manifest"]
    assert man["revision"]["id"] == rev["id"] and man["bend_recipe"]["id"] == "synthetic-a36-2mm" and man["synthetic"] is True
    assert {f["kind"] for f in man["files"]} == {"pdf", "dxf", "step"}
    assert next(f for f in man["files"] if f["kind"] == "dxf")["sha256"] == rev["artifacts"]["dxf"]["sha256"]
    assert man["dxf"]["layers"]["BEND"].startswith("bend centre lines")
    for kind in ("pdf", "dxf", "step", "manifest"):
        u = c.get(f"/api/releases/{rel['id']}/files/{kind}", headers=auth("tech")).json()
        body = c.get(u["url"]).content
        assert len(body) == u["bytes"]
    assert u["filename"] == "conveyor-drip-pan-r1-released-manifest.json"
    _, rev_after = cur(c, job)
    assert rev_after["state"] == "released"
    # same key again: same release, nothing new
    r2, rel2 = release(env, rev, "release-1")
    assert rel2["id"] == rel["id"]


def test_failed_export_leaves_no_release_and_retry_reuses_request(env):
    c, job = env["client"], env["pan_id"]
    _, rev = cur(c, job)
    review(c, job, rev)
    r, rel = release(env, rev, "inject-pdf-failure-1")
    assert rel["status"] == "failed" and rel["files"] == [] and rel["manifest"] is None
    assert rel["errors"][0]["code"] == "KERNEL_EXCEPTION"
    f = c.get(f"/api/releases/{rel['id']}/files/pdf", headers=auth("shop-lead"))
    assert f.status_code == 409 and f.json()["code"] == "NOT_PUBLISHED"
    j, rev_now = cur(c, job)
    assert rev_now["state"] == "reviewed" and not any(x["current"] for x in j["releases"])
    with psycopg.connect(DSN) as conn:
        assert conn.execute("SELECT count(*) FROM releases WHERE status='published'").fetchone()[0] == 0
    r2, rel2 = release(env, rev, "inject-pdf-failure-1")   # retry with the same key
    assert rel2["id"] == rel["id"] and rel2["status"] == "published" and rel2["attempts"] == 2


def test_changed_recipe_requires_review_of_new_revision(env):
    c, job = env["client"], env["pan_id"]
    _, r1 = cur(c, job)
    review(c, job, r1)
    _, rel1 = release(env, r1, "rel-r1")
    assert rel1["status"] == "published"
    r2 = edit(env, job, [{"op": "set_bend_recipe", "feature_id": "base", "recipe_id": "synthetic-a36-2mm", "version": 2}])
    assert r2["state"] == "draft" and r2["number"] == 2
    assert r2["flat"]["blank_size_mm"] != r1["flat"]["blank_size_mm"]        # K changed, blank changed
    r = c.post(f"/api/revisions/{r2['id']}/releases", json={"request_key": "rel-r2"}, headers=auth("shop-lead"))
    assert r.status_code == 409 and r.json()["code"] == "NOT_REVIEWED"
    # the old release stays current until the new one publishes
    j, _ = cur(c, job)
    assert [x["revision_number"] for x in j["releases"] if x["current"]] == [1]
    review(c, job, r2)
    _, rel2 = release(env, r2, "rel-r2")
    j, _ = cur(c, job)
    assert [x["revision_number"] for x in j["releases"] if x["current"]] == [2]
    old = c.get(f"/api/releases/{rel1['id']}", headers=auth("shop-lead")).json()
    assert old["superseded_by"] == rel2["id"] and not old["current"]
    states = {r["number"]: r["state"] for r in j["revisions"]}
    assert states == {1: "superseded", 2: "released"}


def test_changed_dimension_requires_review(env):
    c, job = env["client"], env["pan_id"]
    r2 = edit(env, job, [{"op": "set_flange_height", "feature_id": "flange.px", "height": {"value": 60, "unit": "mm"}}])
    assert r2["state"] == "draft"
    _, r1 = cur(c, job)
    assert r1["id"] == r2["id"]
    r = c.post(f"/api/revisions/{r2['id']}/releases", json={"request_key": "x"}, headers=auth("shop-lead"))
    assert r.json()["code"] == "NOT_REVIEWED"


def test_review_blocked_by_unverified_measurement_and_stale_review(env):
    c, job = env["client"], env["pan_id"]
    _, rev = cur(c, job)
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("UPDATE measurements SET verification_status='unverified' WHERE job_id=%s AND id='meas.pan.hole.x'", (job,))
    r = review(c, job, rev)
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "UNVERIFIED_MEASUREMENT"
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("UPDATE measurements SET verification_status='verified' WHERE job_id=%s", (job,))
    assert review(c, job, rev).status_code == 201
    with psycopg.connect(DSN, autocommit=True) as conn:   # evidence changes after approval
        conn.execute("UPDATE measurements SET normalized_mm=41 WHERE job_id=%s AND id='meas.pan.hole.x'", (job,))
    r = c.post(f"/api/revisions/{rev['id']}/releases", json={"request_key": "after-change"}, headers=auth("shop-lead"))
    assert r.status_code == 409 and r.json()["code"] == "REVIEW_STALE"


def test_state_machine_and_recipe_immutability_in_db(env):
    with psycopg.connect(DSN, autocommit=True) as conn:
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute("UPDATE revisions SET state='released' WHERE state='draft'")
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute("UPDATE bend_recipes SET body='{}'")
