"""ShopForge API (milestone 1: jobs, revisions, previews, apply, downloads).

Rebuilds never run in this process. The API validates an edit against the
base revision, stores a queued preview and returns; the CAD worker builds it.
"""
from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import Body, Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg.types.json import Jsonb

from shopforge_contracts.model import EditError, apply_operations, check_definition, dimension_diff, lock_report
from shopforge_contracts.schemas import schema_errors
from shopforge_contracts.storage import LocalObjectStore

from . import db
from .auth import current_user, require_role, sign_download, verify_download
from .config import OBJECT_ROOT, WEB_DIST

log = logging.getLogger("shopforge.api")
FILE_KINDS = {"step", "dxf", "glb", "selection_map"}


@asynccontextmanager
async def lifespan(app):
    db.pool()
    yield
    db.close()


app = FastAPI(title="ShopForge API", version="0.1.0", lifespan=lifespan)
store = LocalObjectStore(OBJECT_ROOT)


@app.exception_handler(HTTPException)
async def _http_exc(request, exc: HTTPException):
    detail = exc.detail if isinstance(exc.detail, dict) else {"code": "ERROR", "message": str(exc.detail)}
    return JSONResponse(detail, status_code=exc.status_code)


def _event(conn, job_id, actor, kind, detail):
    conn.execute("INSERT INTO events (job_id, actor, kind, detail) VALUES (%s,%s,%s,%s)", (job_id, actor, kind, Jsonb(detail)))


def _uuid(s: str) -> uuid.UUID:
    try:
        return uuid.UUID(s)
    except ValueError:
        raise HTTPException(404, {"code": "NOT_FOUND", "message": "not found"})


def _revision_out(r: dict) -> dict:
    return {"id": str(r["id"]), "job_id": str(r["job_id"]), "number": r["number"], "parent_id": r["parent_id"] and str(r["parent_id"]),
            "state": r["state"], "part_definition": r["part_definition"], "measurement_ids": r["measurement_ids"],
            "build_status": r["build_status"], "checks": r["build_result"].get("checks"), "selection_map": r["build_result"].get("selection_map"),
            "profile": r["build_result"].get("profile"), "timings_ms": r["build_result"].get("timings_ms"),
            "lock_report": lock_report(r["part_definition"]),
            "artifacts": {k: {"sha256": v["sha256"], "bytes": v["bytes"], "media_type": v["media_type"]} for k, v in r["artifact_manifest"].items()},
            "change_set": r["change_set"], "preview_id": r["preview_id"] and str(r["preview_id"]), "created_by": r["created_by"],
            "created_at": r["created_at"].isoformat()}


def _preview_out(p: dict) -> dict:
    br = p["build_result"] or {}
    return {"id": str(p["id"]), "job_id": str(p["job_id"]), "base_revision_id": p["base_revision_id"] and str(p["base_revision_id"]),
            "kind": p["kind"], "source": p["source"], "status": p["status"], "operations": p["operations"],
            "normalized_inputs": p["normalized_inputs"], "dimension_changes": p["dimension_changes"], "lock_report": p["lock_report"],
            "proposed_definition": p["proposed_definition"], "errors": p["errors"], "checks": br.get("checks"),
            "selection_map": br.get("selection_map"), "profile": br.get("profile"), "timings_ms": br.get("timings_ms"),
            "artifacts": {k: {"sha256": v["sha256"], "bytes": v["bytes"]} for k, v in (p["artifact_manifest"] or {}).items()},
            "applied_revision_id": p["applied_revision_id"] and str(p["applied_revision_id"]),
            "created_at": p["created_at"].isoformat(), "finished_at": p["finished_at"] and p["finished_at"].isoformat()}


def create_job(conn, user_id: str, body: dict) -> tuple[str, str]:
    """Create a job, its members and measurements, and queue the seed build."""
    defn = body["part_definition"]
    errs = check_definition(defn)
    if errs:
        raise HTTPException(422, {"code": "INVALID_PART_DEFINITION", "errors": errs})
    job_id, pv_id = uuid.uuid4(), uuid.uuid4()
    with conn.transaction():
        conn.execute("INSERT INTO jobs (id, shop_id, site_id, asset_label, display_units, datum) VALUES (%s,%s,%s,%s,%s,%s)",
                     (job_id, body["shop_id"], body["site_id"], body["asset_label"], body.get("display_units", "mm"), Jsonb(defn["datums"][0])))
        members = {user_id: ["view", "capture", "draft", "release"]}
        for m in body.get("members", []):
            members[m["user_id"]] = m["roles"]
        for uid, roles in members.items():
            conn.execute("INSERT INTO job_members (job_id, user_id, roles) VALUES (%s,%s,%s)", (job_id, uid, roles))
        for m in body.get("measurements", []):
            conn.execute("""INSERT INTO measurements (id, job_id, label, entered_text, entered_unit, normalized_mm, tolerance_mm, source_type,
                            verification_status, evidence, author) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                         (m["id"], job_id, m["label"], m["entered_text"], m["entered_unit"], m["normalized_mm"], m.get("tolerance_mm"),
                          m["source_type"], m["verification_status"], Jsonb(m.get("evidence", [])), m["author"]))
        conn.execute("""INSERT INTO previews (id, job_id, base_revision_id, kind, revision_label, operations, proposed_definition, lock_report, status, created_by)
                        VALUES (%s,%s,NULL,'seed',%s,'[]',%s,%s,'queued',%s)""",
                     (pv_id, job_id, f"{defn['part_id']} r1 draft", Jsonb(defn), Jsonb(lock_report(defn)), user_id))
        conn.execute("INSERT INTO build_queue (preview_id) VALUES (%s)", (pv_id,))
        conn.execute("NOTIFY build_queue")
        _event(conn, job_id, user_id, "job_created", {"seed_preview_id": str(pv_id)})
    return str(job_id), str(pv_id)


@app.get("/api/healthz")
def healthz():
    with db.pool().connection() as conn:
        q = conn.execute("SELECT count(*) FILTER (WHERE status='queued') AS queued, count(*) FILTER (WHERE status='running') AS running FROM build_queue").fetchone()
    return {"ok": True, "queue": q}


@app.get("/api/me")
def me(user=Depends(current_user)):
    return user


@app.post("/api/jobs", status_code=201)
def post_job(body: dict = Body(...), user=Depends(current_user)):
    for k in ("shop_id", "site_id", "asset_label", "part_definition"):
        if k not in body:
            raise HTTPException(422, {"code": "MISSING_FIELD", "message": f"{k} is required"})
    with db.pool().connection() as conn:
        job_id, pv = create_job(conn, user["id"], body)
    return {"job_id": job_id, "seed_preview_id": pv}


@app.get("/api/jobs")
def list_jobs(user=Depends(current_user)):
    with db.pool().connection() as conn:
        rows = conn.execute("""SELECT j.id, j.asset_label, j.shop_id, j.site_id, j.current_revision_id, m.roles, r.number AS current_revision_number
                               FROM jobs j JOIN job_members m ON m.job_id=j.id AND m.user_id=%s
                               LEFT JOIN revisions r ON r.id=j.current_revision_id ORDER BY j.created_at""", (user["id"],)).fetchall()
    return [{**r, "id": str(r["id"]), "current_revision_id": r["current_revision_id"] and str(r["current_revision_id"])} for r in rows]


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str, user=Depends(current_user)):
    jid = _uuid(job_id)
    with db.pool().connection() as conn:
        roles = require_role(conn, jid, user, "view")
        j = conn.execute("SELECT * FROM jobs WHERE id=%s", (jid,)).fetchone()
        meas = conn.execute("SELECT id, label, entered_text, entered_unit, normalized_mm, tolerance_mm, source_type, verification_status, author FROM measurements WHERE job_id=%s ORDER BY id", (jid,)).fetchall()
        revs = conn.execute("SELECT id, number, state, created_by, created_at FROM revisions WHERE job_id=%s ORDER BY number", (jid,)).fetchall()
        seed = conn.execute("SELECT id, status, errors FROM previews WHERE job_id=%s AND kind='seed'", (jid,)).fetchone()
    return {"id": str(j["id"]), "shop_id": j["shop_id"], "site_id": j["site_id"], "asset_label": j["asset_label"], "display_units": j["display_units"],
            "datum": j["datum"], "current_revision_id": j["current_revision_id"] and str(j["current_revision_id"]), "your_roles": roles,
            "measurements": meas, "revisions": [{**r, "id": str(r["id"]), "created_at": r["created_at"].isoformat()} for r in revs],
            "seed": seed and {"preview_id": str(seed["id"]), "status": seed["status"], "errors": seed["errors"]}}


@app.get("/api/jobs/{job_id}/revisions/{revision_id}")
def get_revision(job_id: str, revision_id: str, user=Depends(current_user)):
    jid, rid = _uuid(job_id), _uuid(revision_id)
    with db.pool().connection() as conn:
        require_role(conn, jid, user, "view")
        r = conn.execute("SELECT * FROM revisions WHERE id=%s AND job_id=%s", (rid, jid)).fetchone()
    if not r:
        raise HTTPException(404, {"code": "NOT_FOUND", "message": "revision not found"})
    return _revision_out(r)


@app.post("/api/jobs/{job_id}/previews", status_code=201)
def post_preview(job_id: str, body: dict = Body(...), user=Depends(current_user)):
    jid = _uuid(job_id)
    errs = schema_errors("preview_request.v1.json", body)
    if errs:
        raise HTTPException(422, {"code": "INVALID_OPERATION", "errors": errs})
    with db.pool().connection() as conn:
        require_role(conn, jid, user, "draft")
        job = conn.execute("SELECT current_revision_id FROM jobs WHERE id=%s", (jid,)).fetchone()
        base = conn.execute("SELECT * FROM revisions WHERE id=%s AND job_id=%s", (_uuid(body["base_revision_id"]), jid)).fetchone()
        if not base:
            raise HTTPException(404, {"code": "NOT_FOUND", "message": "base revision not found in this job"})
        if base["id"] != job["current_revision_id"]:
            cur = conn.execute("SELECT * FROM revisions WHERE id=%s", (job["current_revision_id"],)).fetchone()
            raise HTTPException(409, {"code": "STALE_BASE", "message": f"r{base['number']} is no longer the current draft; review the edit against r{cur['number']}",
                                      "current_revision": _revision_out(cur), "proposed_operations": body["operations"]})
        pv_id = uuid.uuid4()
        label = f"{base['part_definition']['part_id']} r{base['number'] + 1} draft"
        try:
            new_def, normalized = apply_operations(base["part_definition"], body["operations"])
            status, errors = "queued", []
            diff, locks = dimension_diff(base["part_definition"], new_def), lock_report(new_def)
        except EditError as e:
            new_def, normalized, status, errors, diff, locks = None, [], "rejected", e.errors, [], lock_report(base["part_definition"])
        with conn.transaction():
            conn.execute("""INSERT INTO previews (id, job_id, base_revision_id, kind, source, revision_label, operations, normalized_inputs,
                              proposed_definition, dimension_changes, lock_report, status, errors, created_by, finished_at)
                            VALUES (%s,%s,%s,'edit',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s, CASE WHEN %s='rejected' THEN now() END)""",
                         (pv_id, jid, base["id"], body.get("source", "numeric"), label, Jsonb(body["operations"]), Jsonb(normalized),
                          Jsonb(new_def) if new_def else None, Jsonb(diff), Jsonb(locks), status, Jsonb(errors), user["id"], status))
            if status == "queued":
                conn.execute("INSERT INTO build_queue (preview_id) VALUES (%s)", (pv_id,))
                conn.execute("NOTIFY build_queue")
            _event(conn, jid, user["id"], "preview_created", {"preview_id": str(pv_id), "status": status, "ops": [o["op"] for o in body["operations"]],
                                                              "error_codes": [e["code"] for e in errors]})
        p = conn.execute("SELECT * FROM previews WHERE id=%s", (pv_id,)).fetchone()
    return _preview_out(p)


def _load_preview(conn, preview_id: str, user, role: str) -> dict:
    p = conn.execute("SELECT * FROM previews WHERE id=%s", (_uuid(preview_id),)).fetchone()
    if not p:
        raise HTTPException(404, {"code": "NOT_FOUND", "message": "preview not found"})
    require_role(conn, p["job_id"], user, role)
    return p


@app.get("/api/previews/{preview_id}")
def get_preview(preview_id: str, user=Depends(current_user)):
    with db.pool().connection() as conn:
        return _preview_out(_load_preview(conn, preview_id, user, "view"))


@app.post("/api/previews/{preview_id}/apply", status_code=201)
def apply_preview(preview_id: str, user=Depends(current_user)):
    with db.pool().connection() as conn:
        p = _load_preview(conn, preview_id, user, "draft")
        with conn.transaction():
            job = conn.execute("SELECT * FROM jobs WHERE id=%s FOR UPDATE", (p["job_id"],)).fetchone()
            p = conn.execute("SELECT * FROM previews WHERE id=%s FOR UPDATE", (p["id"],)).fetchone()
            if p["kind"] != "edit":
                raise HTTPException(409, {"code": "NOT_APPLICABLE", "message": "seed builds are applied automatically"})
            if p["status"] == "applied":
                rev = conn.execute("SELECT * FROM revisions WHERE id=%s", (p["applied_revision_id"],)).fetchone()
                return {"revision": _revision_out(rev), "idempotent_replay": True}
            if p["status"] in ("queued", "running"):
                raise HTTPException(409, {"code": "PREVIEW_NOT_READY", "message": "the rebuild for this preview has not finished"})
            if p["status"] != "succeeded":
                raise HTTPException(422, {"code": "PREVIEW_NOT_APPLICABLE", "message": f"preview status is {p['status']}", "errors": p["errors"]})
            if p["base_revision_id"] != job["current_revision_id"]:
                cur = conn.execute("SELECT * FROM revisions WHERE id=%s", (job["current_revision_id"],)).fetchone()
                conn.execute("UPDATE previews SET status='superseded' WHERE id=%s", (p["id"],))
                _event(conn, job["id"], user["id"], "apply_conflict", {"preview_id": str(p["id"]), "current_revision_id": str(cur["id"])})
                conflict = {"code": "STALE_PREVIEW", "message": f"this preview was built on an older draft; the current draft is r{cur['number']}. Review the proposed operations against it.",
                            "current_revision": _revision_out(cur), "proposed_operations": p["operations"]}
            else:
                conflict = None
                base = conn.execute("SELECT number, measurement_ids FROM revisions WHERE id=%s", (p["base_revision_id"],)).fetchone()
                rev_id = uuid.uuid4()
                build_result = p["build_result"]
                conn.execute("""INSERT INTO revisions (id, job_id, number, parent_id, part_definition, measurement_ids, build_status, build_result,
                                  artifact_manifest, change_set, preview_id, created_by)
                                VALUES (%s,%s,%s,%s,%s,%s,'succeeded',%s,%s,%s,%s,%s)""",
                             (rev_id, job["id"], base["number"] + 1, p["base_revision_id"], Jsonb(p["proposed_definition"]), base["measurement_ids"],
                              Jsonb(build_result), Jsonb(p["artifact_manifest"]),
                              Jsonb({"operations": p["operations"], "normalized_inputs": p["normalized_inputs"], "dimension_changes": p["dimension_changes"], "source": p["source"]}),
                              p["id"], user["id"]))
                conn.execute("UPDATE jobs SET current_revision_id=%s WHERE id=%s", (rev_id, job["id"]))
                conn.execute("UPDATE previews SET status='applied', applied_revision_id=%s WHERE id=%s", (rev_id, p["id"]))
                _event(conn, job["id"], user["id"], "preview_applied", {"preview_id": str(p["id"]), "revision_id": str(rev_id)})
        if conflict:
            raise HTTPException(409, conflict)
        rev = conn.execute("SELECT * FROM revisions WHERE id=%s", (rev_id,)).fetchone()
    return {"revision": _revision_out(rev), "idempotent_replay": False}


def _download(conn, job_id, manifest: dict, kind: str, filename_stem: str, user) -> dict:
    if kind not in FILE_KINDS or kind not in (manifest or {}):
        raise HTTPException(404, {"code": "NOT_FOUND", "message": f"no {kind} artifact"})
    a = manifest[kind]
    fname = f"{filename_stem}.{a['ext']}"
    token, exp = sign_download(str(job_id), a["sha256"], fname, a["media_type"])
    _event(conn, job_id, user["id"], "download_url_issued", {"kind": kind, "sha256": a["sha256"]})
    return {"url": f"/api/files/{token}", "expires_at": exp, "filename": fname, "sha256": a["sha256"], "bytes": a["bytes"]}


@app.get("/api/jobs/{job_id}/revisions/{revision_id}/files/{kind}")
def revision_file_url(job_id: str, revision_id: str, kind: str, user=Depends(current_user)):
    jid, rid = _uuid(job_id), _uuid(revision_id)
    with db.pool().connection() as conn:
        require_role(conn, jid, user, "view")
        r = conn.execute("SELECT number, part_definition, artifact_manifest FROM revisions WHERE id=%s AND job_id=%s", (rid, jid)).fetchone()
        if not r:
            raise HTTPException(404, {"code": "NOT_FOUND", "message": "revision not found"})
        stem = f"{r['part_definition']['part_id']}-r{r['number']}-draft"
        return _download(conn, jid, r["artifact_manifest"], kind, stem, user)


@app.get("/api/previews/{preview_id}/files/{kind}")
def preview_file_url(preview_id: str, kind: str, user=Depends(current_user)):
    with db.pool().connection() as conn:
        p = _load_preview(conn, preview_id, user, "view")
        return _download(conn, p["job_id"], p["artifact_manifest"], kind, f"preview-{str(p['id'])[:8]}", user)


@app.get("/api/files/{token}")
def get_file(token: str):
    d = verify_download(token)
    with db.pool().connection() as conn:
        a = conn.execute("SELECT object_key FROM artifacts WHERE job_id=%s AND sha256=%s", (d["j"], d["s"])).fetchone()
    if not a:
        raise HTTPException(404, {"code": "NOT_FOUND", "message": "artifact not found"})
    return FileResponse(store.path(a["object_key"]), media_type=d["m"], filename=d["f"], headers={"Cache-Control": "private, no-store"})


if WEB_DIST.is_dir():
    app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
