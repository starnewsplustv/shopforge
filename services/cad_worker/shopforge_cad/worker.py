"""Queue consumer: claims rebuilds from PostgreSQL and runs them in bounded children.

    python -m shopforge_cad.worker            # run forever
    python -m shopforge_cad.worker --drain    # process the queue and exit

Uses FOR UPDATE SKIP LOCKED, so several workers can run side by side. Items
left 'running' by a crashed worker are requeued after a grace period.
"""
from __future__ import annotations

import json
import logging
import os
import socket
import sys
import tempfile
import time
import uuid

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from shopforge_contracts.storage import LocalObjectStore

from .runner import DEFAULT_TIMEOUT_S, WarmRunner

log = logging.getLogger("shopforge.cad_worker")

MEDIA = {"step": ("step", "model/step"), "dxf": ("dxf", "image/vnd.dxf"), "glb": ("glb", "model/gltf-binary"), "selection_map": ("json", "application/json"),
         "pdf": ("pdf", "application/pdf"), "manifest": ("json", "application/json")}
MAX_ATTEMPTS = 3


def claim(conn) -> dict | None:
    with conn.transaction():
        row = conn.execute(
            """UPDATE build_queue SET status='running', attempts=attempts+1, started_at=clock_timestamp(), worker=%s
               WHERE id = (SELECT id FROM build_queue WHERE status='queued' ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1)
               RETURNING id, preview_id, release_id, enqueued_at, started_at""", (socket.gethostname() + ":" + str(os.getpid()),)).fetchone()
        if row and row["preview_id"]:
            conn.execute("UPDATE previews SET status='running' WHERE id=%s AND status='queued'", (row["preview_id"],))
        elif row:
            conn.execute("UPDATE releases SET status='building', attempts=attempts+1 WHERE id=%s AND status='queued'", (row["release_id"],))
    return row


def requeue_stale(conn, grace_s: float) -> int:
    with conn.transaction():
        cur = conn.execute(
            """UPDATE build_queue SET status = CASE WHEN attempts >= %s THEN 'done' ELSE 'queued' END
               WHERE status='running' AND started_at < clock_timestamp() - make_interval(secs => %s) RETURNING preview_id, release_id, status""",
            (MAX_ATTEMPTS, grace_s))
        rows = cur.fetchall()
        for r in rows:
            if r["release_id"]:
                if r["status"] == "done":
                    conn.execute("""UPDATE releases SET status='failed', errors=%s WHERE id=%s AND status IN ('queued','building')""",
                                 (Jsonb([{"code": "RELEASE_ABANDONED", "message": "worker stopped during export too many times"}]), r["release_id"]))
                else:
                    conn.execute("UPDATE releases SET status='queued' WHERE id=%s AND status='building'", (r["release_id"],))
            elif r["status"] == "done":
                conn.execute("""UPDATE previews SET status='failed', finished_at=now(),
                                errors=%s WHERE id=%s AND status IN ('queued','running')""",
                             (Jsonb([{"code": "REBUILD_ABANDONED", "message": "worker stopped during rebuild too many times"}]), r["preview_id"]))
            else:
                conn.execute("UPDATE previews SET status='queued' WHERE id=%s AND status='running'", (r["preview_id"],))
    return len(rows)


def load_recipe(conn, defn: dict) -> dict | None:
    ref = defn.get("bend_recipe")
    if not ref:
        return None
    row = conn.execute("SELECT body FROM bend_recipes WHERE id=%s AND version=%s", (ref["id"], ref["version"])).fetchone()
    return row["body"] if row else None


def process(conn, store: LocalObjectStore, runner: WarmRunner, item: dict) -> dict:
    if item.get("release_id"):
        from .release import process_release
        return process_release(conn, store, runner, item)
    pv = conn.execute("SELECT * FROM previews WHERE id=%s", (item["preview_id"],)).fetchone()
    job_id = str(pv["job_id"])
    with tempfile.TemporaryDirectory(prefix="shopforge-build-") as out:
        res = runner.run({"definition": pv["proposed_definition"], "recipe": load_recipe(conn, pv["proposed_definition"]),
                          "out_dir": out, "label": pv["revision_label"]})
        manifest = {}
        if res["status"] == "succeeded":
            for kind, fname in res["files"].items():
                ext, media = MEDIA[kind]
                sha, key, size = store.put_file(job_id, os.path.join(out, fname), ext)
                manifest[kind] = {"sha256": sha, "object_key": key, "bytes": size, "media_type": media, "ext": ext}
    timings = res.get("timings_ms", {})
    timings["queue_wait_ms"] = round((item["started_at"] - item["enqueued_at"]).total_seconds() * 1000, 2)
    build_result = {k: res.get(k) for k in ("status", "checks", "conflicts", "selection_map", "profile", "flat")} | {"timings_ms": timings}
    with conn.transaction():
        for kind, m in manifest.items():
            conn.execute("""INSERT INTO artifacts (job_id, sha256, kind, object_key, bytes, media_type)
                            VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                         (job_id, m["sha256"], kind, m["object_key"], m["bytes"], m["media_type"]))
        status = res["status"]
        conn.execute("""UPDATE previews SET status=%s, errors=%s, build_result=%s, artifact_manifest=%s, finished_at=clock_timestamp()
                        WHERE id=%s""", (status, Jsonb(res.get("errors", []) + res.get("conflicts", [])), Jsonb(build_result),
                                         Jsonb(manifest) if manifest else None, pv["id"]))
        if pv["kind"] == "seed" and status == "succeeded":
            rev_id = uuid.uuid4()
            conn.execute("""INSERT INTO revisions (id, job_id, number, parent_id, part_definition, measurement_ids, build_status,
                              build_result, artifact_manifest, change_set, preview_id, created_by)
                            VALUES (%s,%s,1,NULL,%s,%s,'succeeded',%s,%s,%s,%s,%s)""",
                         (rev_id, job_id, Jsonb(pv["proposed_definition"]), _measurement_ids(pv["proposed_definition"]),
                          Jsonb(build_result), Jsonb(manifest), Jsonb({"operations": [], "normalized_inputs": [], "dimension_changes": [], "seed": True}),
                          pv["id"], pv["created_by"]))
            conn.execute("UPDATE jobs SET current_revision_id=%s WHERE id=%s AND current_revision_id IS NULL", (rev_id, job_id))
            conn.execute("UPDATE previews SET status='applied', applied_revision_id=%s WHERE id=%s", (rev_id, pv["id"]))
        conn.execute("UPDATE build_queue SET status='done', finished_at=clock_timestamp() WHERE id=%s", (item["id"],))
        conn.execute("INSERT INTO events (job_id, actor, kind, detail) VALUES (%s,'cad-worker','rebuild_finished',%s)",
                     (job_id, Jsonb({"preview_id": str(pv["id"]), "status": status, "timings_ms": timings})))
        conn.execute("SELECT pg_notify('preview_done', %s)", (str(pv["id"]),))
    log.info("preview %s %s timings=%s", pv["id"], status, json.dumps(timings))
    return res


def _measurement_ids(defn: dict) -> list[str]:
    from shopforge_contracts.model import measurement_refs
    return measurement_refs(defn)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    dsn = os.environ.get("SHOPFORGE_DATABASE_URL", "postgresql://shopforge@127.0.0.1:5433/shopforge")
    store = LocalObjectStore(os.environ.get("SHOPFORGE_OBJECT_ROOT", "var/objects"))
    drain = "--drain" in sys.argv
    runner = WarmRunner()
    log.info("warming CAD child: %.0f ms", runner.warm())
    conn = psycopg.connect(dsn, autocommit=True, row_factory=dict_row)
    conn.execute("LISTEN build_queue")
    try:
        while True:
            requeue_stale(conn, grace_s=DEFAULT_TIMEOUT_S * 2)
            item = claim(conn)
            if item:
                try:
                    process(conn, store, runner, item)
                except Exception:
                    log.exception("rebuild bookkeeping failed for %s; will be requeued", item["preview_id"])
                continue
            if drain:
                break
            for _ in conn.notifies(timeout=2.0, stop_after=1):
                pass
    finally:
        runner.close()
        conn.close()


if __name__ == "__main__":
    main()
