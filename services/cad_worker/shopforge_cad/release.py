"""Release export: build the shop packet for one reviewed revision and publish it atomically.

The packet is PDF + 1:1 DXF + STEP + manifest. Files go to content-addressed
storage first; the release only becomes visible when one transaction flips it
to 'published'. Any failure leaves status 'failed' with no files exposed, and a
retry reuses the same release row (same request key).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile

from psycopg.types.json import Jsonb

from shopforge_contracts.storage import LocalObjectStore

from .runner import WarmRunner

log = logging.getLogger("shopforge.release")

DXF_LAYERS = {"CUT": "cut contours (outer profile and holes); nominal geometry, no kerf offset",
              "BEND": "bend centre lines; marks only, never cut"}


def canonical_sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _fail(conn, rel_id, item_id, errors):
    with conn.transaction():
        conn.execute("UPDATE releases SET status='failed', errors=%s WHERE id=%s AND status='building'", (Jsonb(errors), rel_id))
        conn.execute("UPDATE build_queue SET status='done', finished_at=clock_timestamp() WHERE id=%s", (item_id,))
        conn.execute("SELECT pg_notify('release_done', %s)", (str(rel_id),))
    log.warning("release %s failed: %s", rel_id, [e.get("code") for e in errors])
    return {"status": "failed", "errors": errors}


def process_release(conn, store: LocalObjectStore, runner: WarmRunner, item: dict) -> dict:
    from .worker import MEDIA, load_recipe
    rel = conn.execute("SELECT * FROM releases WHERE id=%s", (item["release_id"],)).fetchone()
    rev = conn.execute("SELECT * FROM revisions WHERE id=%s", (rel["revision_id"],)).fetchone()
    review = conn.execute("SELECT * FROM revision_reviews WHERE id=%s", (rel["review_id"],)).fetchone()
    job = conn.execute("SELECT * FROM jobs WHERE id=%s", (rel["job_id"],)).fetchone()
    defn = rev["part_definition"]
    recipe = load_recipe(conn, defn)
    job_id = str(job["id"])
    meta = {"revision_number": rev["number"], "revision_id": str(rev["id"]), "state": "released", "reviewer": review["reviewer"],
            "reviewed_at": review["created_at"].strftime("%Y-%m-%d"), "release_id": str(rel["id"]), "job_label": job["asset_label"],
            "synthetic": job["is_synthetic"], "dxf_sha256": rev["artifact_manifest"]["dxf"]["sha256"], "step_sha256": rev["artifact_manifest"]["step"]["sha256"]}
    req = {"definition": defn, "recipe": recipe, "mode": "release", "label": f"{defn['part_id']} r{rev['number']} draft", "drawing_meta": meta}
    if os.environ.get("SHOPFORGE_ALLOW_FAULT_INJECTION") == "1" and (rel["request_key"] or "").startswith("inject-pdf-failure") and rel["attempts"] <= 1:
        req["inject_failure"] = "pdf"
    with tempfile.TemporaryDirectory(prefix="shopforge-release-") as out:
        req["out_dir"] = out
        res = runner.run(req)
        if res["status"] != "succeeded":
            return _fail(conn, rel["id"], item["id"], res.get("errors") or [{"code": "EXPORT_FAILED", "message": "export failed"}])
        # The packet must be the revision that was reviewed: STEP and DXF are rebuilt and must match byte for byte.
        stored = {}
        for kind in ("step", "dxf", "pdf"):
            ext, media = MEDIA[kind]
            sha, key, size = store.put_file(job_id, os.path.join(out, res["files"][kind]), ext)
            stored[kind] = {"sha256": sha, "object_key": key, "bytes": size, "media_type": media, "ext": ext}
        mism = [k for k in ("step", "dxf") if stored[k]["sha256"] != rev["artifact_manifest"][k]["sha256"]]
        if mism:
            return _fail(conn, rel["id"], item["id"], [{"code": "RELEASE_MISMATCH", "message": f"rebuilt {mism} differ from the reviewed revision"}])
        stem = f"{defn['part_id']}-r{rev['number']}"
        manifest = {
            "schema": "shopforge.release_manifest/1",
            "release_id": str(rel["id"]), "job_id": job_id, "synthetic": job["is_synthetic"],
            "revision": {"id": str(rev["id"]), "number": rev["number"], "definition_sha256": canonical_sha(defn)},
            "review": {"id": str(review["id"]), "reviewer": review["reviewer"], "at": review["created_at"].isoformat(), "binding_sha256": canonical_sha(review["binding"])},
            "bend_recipe": recipe and {"id": recipe["id"], "version": recipe["version"], "status": recipe["status"], "body_sha256": canonical_sha(recipe)},
            "measurements": review["binding"]["measurements"],
            "units": "mm", "frame": "right-handed-z-up, part datum at origin",
            "flat": res.get("flat"),
            "checks": res["checks"],
            "files": [{"name": f"{stem}.{v['ext']}", "kind": k, "sha256": v["sha256"], "bytes": v["bytes"], "media_type": v["media_type"]} for k, v in sorted(stored.items())],
            "dxf": {"version": "AC1015 (R2000)", "insunits": 4, "layers": DXF_LAYERS, "scale": "1:1"},
        }
        mpath = os.path.join(out, "manifest.json")
        with open(mpath, "w") as fh:
            json.dump(manifest, fh, sort_keys=True, indent=1)
        msha, mkey, msize = store.put_file(job_id, mpath, "json")
        stored["manifest"] = {"sha256": msha, "object_key": mkey, "bytes": msize, "media_type": "application/json", "ext": "json"}
    with conn.transaction():
        conn.execute("SELECT id FROM jobs WHERE id=%s FOR UPDATE", (job_id,))
        cur_rel = conn.execute("SELECT status FROM releases WHERE id=%s FOR UPDATE", (rel["id"],)).fetchone()
        cur_rev = conn.execute("SELECT state FROM revisions WHERE id=%s", (rev["id"],)).fetchone()
        if cur_rel["status"] != "building" or cur_rev["state"] != "reviewed":
            conn.execute("UPDATE build_queue SET status='done', finished_at=clock_timestamp() WHERE id=%s", (item["id"],))
            conn.execute("UPDATE releases SET status='failed', errors=%s WHERE id=%s AND status='building'",
                         (Jsonb([{"code": "STATE_CHANGED", "message": f"revision is {cur_rev['state']}; release {cur_rel['status']}"}]), rel["id"]))
            return {"status": "failed"}
        for kind, v in stored.items():
            conn.execute("""INSERT INTO artifacts (job_id, sha256, kind, object_key, bytes, media_type) VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                         (job_id, v["sha256"], kind, v["object_key"], v["bytes"], v["media_type"]))
        prev = conn.execute("SELECT id, revision_id FROM releases WHERE job_id=%s AND status='published' AND superseded_by IS NULL", (job_id,)).fetchone()
        if prev:
            conn.execute("UPDATE releases SET superseded_by=%s WHERE id=%s", (rel["id"], prev["id"]))
        conn.execute("UPDATE revisions SET state='superseded' WHERE job_id=%s AND state IN ('released','reviewed') AND id<>%s", (job_id, rev["id"]))
        conn.execute("UPDATE revisions SET state='released' WHERE id=%s", (rev["id"],))
        conn.execute("""UPDATE releases SET status='published', errors='[]', manifest=%s, manifest_sha256=%s, published_at=clock_timestamp() WHERE id=%s""",
                     (Jsonb({**manifest, "_objects": stored}), msha, rel["id"]))
        conn.execute("UPDATE build_queue SET status='done', finished_at=clock_timestamp() WHERE id=%s", (item["id"],))
        conn.execute("INSERT INTO events (job_id, actor, kind, detail) VALUES (%s,'cad-worker','release_published',%s)",
                     (job_id, Jsonb({"release_id": str(rel["id"]), "revision_id": str(rev["id"]), "manifest_sha256": msha})))
        conn.execute("SELECT pg_notify('release_done', %s)", (str(rel["id"]),))
    log.info("release %s published (%s)", rel["id"], msha[:12])
    return {"status": "published", "manifest_sha256": msha}
