"""Field capture sync (milestone 3).

Protocol, all steps safe to retry:
  1. POST /api/jobs/{job}/captures            manifest -> capture row; returns the blobs still missing
  2. PUT  /api/captures/{id}/blobs/{blob_id}  raw bytes, checked against the manifest's sha256 and size
  3. POST /api/captures/{id}/finalize         needs every blob; creates unverified measurements once
Then the browser reads GET /api/jobs/{job}/evidence and a shop lead verifies
or rejects each measurement.

Notes, transcripts and labels are stored as data. Nothing here interprets them.
"""
from __future__ import annotations

import hashlib
import json
import uuid

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from psycopg.types.json import Jsonb

from shopforge_contracts.capture import EXT, capture_problems, normalized_measurements
from shopforge_contracts.media import jpeg_metadata, sniff_ok

from . import db
from .auth import current_user, require_role, sign_download
from .main import _event, _uuid, store
from .pilot_gate import require_pilot_scope

router = APIRouter()
MAX_BLOB_BYTES = 50 * 1024 * 1024


def _canon(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _state(conn, cap: dict) -> dict:
    blobs = conn.execute("SELECT blob_id, received_at FROM capture_blobs WHERE capture_id=%s ORDER BY blob_id", (cap["id"],)).fetchall()
    missing = [b["blob_id"] for b in blobs if b["received_at"] is None]
    return {"capture_id": str(cap["id"]), "job_id": str(cap["job_id"]), "status": cap["status"],
            "missing_blobs": missing, "blob_count": len(blobs),
            "upload_urls": {b: f"/api/captures/{cap['id']}/blobs/{b}" for b in missing},
            "finalize_url": f"/api/captures/{cap['id']}/finalize",
            "finalized_at": cap["finalized_at"] and cap["finalized_at"].isoformat()}


@router.post("/api/jobs/{job_id}/captures")
def create_capture(job_id: str, body: dict = Body(...), user=Depends(current_user)):
    jid = _uuid(job_id)
    with db.pool().connection() as conn:
        require_role(conn, jid, user, "capture")
        require_pilot_scope(conn, jid, "capture")
        problems = capture_problems(body)
        if problems:
            raise HTTPException(422, {"code": "INVALID_CAPTURE", "errors": problems})
        if body["job_id"] != str(jid):
            raise HTTPException(422, {"code": "INVALID_CAPTURE", "errors": [{"code": "JOB_MISMATCH", "path": "/job_id", "message": "manifest is for another job"}]})
        cid = _uuid(body["capture_id"])
        sha = _canon(body)
        with conn.transaction():
            conn.execute("SELECT id FROM jobs WHERE id=%s FOR UPDATE", (jid,))
            cap = conn.execute("SELECT * FROM captures WHERE id=%s", (cid,)).fetchone()
            if cap:
                if cap["job_id"] != jid or cap["manifest_sha256"] != sha:
                    raise HTTPException(409, {"code": "CAPTURE_CONFLICT", "message": "this capture_id was already used with a different manifest"})
                conn.execute("UPDATE captures SET create_requests=create_requests+1 WHERE id=%s", (cid,))
                return {**_state(conn, cap), "idempotent_replay": True}
            ids = [m["measurement_id"] for m in body["measurements"]]
            taken = conn.execute("SELECT id FROM measurements WHERE job_id=%s AND id = ANY(%s)", (jid, ids)).fetchall()
            if taken:
                raise HTTPException(409, {"code": "MEASUREMENT_ID_TAKEN", "message": "measurement ids must be new on this job",
                                          "measurement_ids": [t["id"] for t in taken]})
            conn.execute("INSERT INTO captures (id, job_id, manifest, manifest_sha256, status, created_by) VALUES (%s,%s,%s,%s,'receiving',%s)",
                         (cid, jid, Jsonb(body), sha, user["id"]))
            for b in body["blobs"]:
                conn.execute("INSERT INTO capture_blobs (capture_id, blob_id, sha256, bytes, media_type, kind) VALUES (%s,%s,%s,%s,%s,%s)",
                             (cid, b["blob_id"], b["sha256"], b["bytes"], b["media_type"], b["kind"]))
            _event(conn, jid, user["id"], "capture_started", {"capture_id": str(cid), "blobs": len(body["blobs"]),
                                                               "measurements": len(ids), "platform": body["device"]["platform"]})
            cap = conn.execute("SELECT * FROM captures WHERE id=%s", (cid,)).fetchone()
            return {**_state(conn, cap), "idempotent_replay": False}


def _load_capture(conn, capture_id: str, user, role: str) -> dict:
    cap = conn.execute("SELECT * FROM captures WHERE id=%s", (_uuid(capture_id),)).fetchone()
    if not cap:
        raise HTTPException(404, {"code": "NOT_FOUND", "message": "capture not found"})
    require_role(conn, cap["job_id"], user, role)
    return cap


def _put_blob(capture_id: str, blob_id: str, data: bytes, user: dict) -> dict:
    with db.pool().connection() as conn:
        cap = _load_capture(conn, capture_id, user, "capture")
        with conn.transaction():
            b = conn.execute("SELECT * FROM capture_blobs WHERE capture_id=%s AND blob_id=%s FOR UPDATE", (cap["id"], blob_id)).fetchone()
            if not b:
                raise HTTPException(404, {"code": "NOT_FOUND", "message": f"blob {blob_id} is not in this capture's manifest"})
            conn.execute("UPDATE capture_blobs SET put_requests=put_requests+1 WHERE capture_id=%s AND blob_id=%s", (cap["id"], blob_id))
            if b["received_at"] is not None:
                return {"blob_id": blob_id, "sha256": b["sha256"], "stored": False, "already_received": True}
        # validate outside the row lock; a bad upload leaves the blob missing so the phone can retry
        sha = hashlib.sha256(data).hexdigest()
        if len(data) != b["bytes"] or sha != b["sha256"]:
            raise HTTPException(422, {"code": "BLOB_MISMATCH", "message": f"expected {b['bytes']} bytes with sha256 {b['sha256'][:12]}..., got {len(data)} bytes {sha[:12]}..."})
        if not sniff_ok(data, b["media_type"]):
            raise HTTPException(422, {"code": "MEDIA_TYPE_MISMATCH", "message": f"content is not {b['media_type']}"})
        if b["media_type"] == "image/jpeg" and not cap["manifest"].get("location_recorded", False):
            md = jpeg_metadata(data)
            if md["gps"]:
                raise HTTPException(422, {"code": "LOCATION_METADATA", "message": "photo carries GPS metadata; strip it on the phone or mark the capture location_recorded"})
        key, size = store.put_bytes(str(cap["job_id"]), data, sha, EXT[b["media_type"]])
        with conn.transaction():
            conn.execute("""INSERT INTO artifacts (job_id, sha256, kind, object_key, bytes, media_type) VALUES (%s,%s,%s,%s,%s,%s)
                            ON CONFLICT (job_id, sha256) DO NOTHING""", (cap["job_id"], sha, f"capture_{b['kind']}", key, size, b["media_type"]))
            upd = conn.execute("""UPDATE capture_blobs SET received_at=now(), stored_count=stored_count+1
                                  WHERE capture_id=%s AND blob_id=%s AND received_at IS NULL RETURNING blob_id""", (cap["id"], blob_id)).fetchone()
        return {"blob_id": blob_id, "sha256": sha, "stored": upd is not None, "already_received": upd is None}


@router.put("/api/captures/{capture_id}/blobs/{blob_id}")
async def put_blob(capture_id: str, blob_id: str, request: Request, user=Depends(current_user)):
    cl = request.headers.get("content-length")
    if cl and int(cl) > MAX_BLOB_BYTES:
        raise HTTPException(413, {"code": "TOO_LARGE", "message": "blob exceeds 50 MB"})
    data = await request.body()
    if len(data) > MAX_BLOB_BYTES:
        raise HTTPException(413, {"code": "TOO_LARGE", "message": "blob exceeds 50 MB"})
    return await run_in_threadpool(_put_blob, capture_id, blob_id, data, user)


@router.post("/api/captures/{capture_id}/finalize")
def finalize_capture(capture_id: str, user=Depends(current_user)):
    with db.pool().connection() as conn:
        cap = _load_capture(conn, capture_id, user, "capture")
        with conn.transaction():
            cap = conn.execute("SELECT * FROM captures WHERE id=%s FOR UPDATE", (cap["id"],)).fetchone()
            conn.execute("UPDATE captures SET finalize_requests=finalize_requests+1 WHERE id=%s", (cap["id"],))
            if cap["status"] == "finalized":
                return {**_state(conn, cap), "idempotent_replay": True, "measurements_created": 0}
            st = _state(conn, cap)
            if st["missing_blobs"]:
                raise HTTPException(409, {"code": "BLOBS_MISSING", "message": f"{len(st['missing_blobs'])} file(s) not uploaded yet", "missing_blobs": st["missing_blobs"]})
            m = cap["manifest"]
            n = 0
            for x in normalized_measurements(m):
                evidence = [{"capture_id": str(cap["id"]), "anchor": x.get("anchor"), "mark_ids": x.get("mark_ids", [])}]
                r = conn.execute("""INSERT INTO measurements (id, job_id, label, entered_text, entered_unit, normalized_mm, tolerance_mm, tolerance_text,
                                      source_type, verification_status, evidence, author, capture_id, anchor, mark_ids,
                                      entry_method, entry_seconds, entry_edits, heard_text)
                                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'unverified',%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id""",
                                 (x["measurement_id"], cap["job_id"], x["label"], x["entered_text"], x["entered_unit"], x["normalized_mm"],
                                  x["tolerance_mm"], x.get("tolerance_text"), x["source_type"], Jsonb(evidence), cap["created_by"], cap["id"],
                                  Jsonb(x.get("anchor")), x.get("mark_ids", []), (x.get("entry") or {}).get("method"),
                                  (x.get("entry") or {}).get("seconds"), (x.get("entry") or {}).get("edits"),
                                  (x.get("entry") or {}).get("heard_text"))).fetchone()
                if r is None:
                    raise HTTPException(409, {"code": "MEASUREMENT_ID_TAKEN", "message": f"measurement {x['measurement_id']} already exists on this job"})
                n += 1
            conn.execute("UPDATE captures SET status='finalized', finalized_at=now() WHERE id=%s", (cap["id"],))
            _event(conn, cap["job_id"], user["id"], "capture_finalized", {"capture_id": str(cap["id"]), "measurements": n,
                                                                          "notes": len(m["notes"]), "photos": len(m["photos"])})
            cap = conn.execute("SELECT * FROM captures WHERE id=%s", (cap["id"],)).fetchone()
            return {**_state(conn, cap), "idempotent_replay": False, "measurements_created": n}


@router.get("/api/captures/{capture_id}")
def get_capture(capture_id: str, user=Depends(current_user)):
    with db.pool().connection() as conn:
        cap = _load_capture(conn, capture_id, user, "view")
        return _state(conn, cap)


def _url(job_id, sha, media_type, name) -> str:
    token, _ = sign_download(str(job_id), sha, name, media_type)
    return f"/api/files/{token}"


@router.get("/api/jobs/{job_id}/evidence")
def job_evidence(job_id: str, user=Depends(current_user)):
    """Everything captured for a job, laid out for the browser evidence panel.
    Each note and measurement carries its original photo (signed URL to the uploaded bytes), anchor, unit and source."""
    jid = _uuid(job_id)
    with db.pool().connection() as conn:
        roles = require_role(conn, jid, user, "view")
        caps = conn.execute("SELECT * FROM captures WHERE job_id=%s AND status='finalized' ORDER BY created_at", (jid,)).fetchall()
        pending = conn.execute("SELECT count(*) AS n FROM captures WHERE job_id=%s AND status<>'finalized'", (jid,)).fetchone()["n"]
        meas = conn.execute("""SELECT id, label, entered_text, entered_unit, normalized_mm, tolerance_mm, tolerance_text, source_type,
                                      verification_status, author, capture_id, anchor, mark_ids, verified_by, verified_at, verification_note
                               FROM measurements WHERE job_id=%s ORDER BY created_at, id""", (jid,)).fetchall()
        used = conn.execute("SELECT DISTINCT unnest(measurement_ids) AS id FROM revisions WHERE job_id=%s", (jid,)).fetchall()
    used_ids = {u["id"] for u in used}
    out = []
    for c in caps:
        m = c["manifest"]
        blobs = {b["blob_id"]: b for b in m["blobs"]}
        photos = {}
        for p in m["photos"]:
            b = blobs[p["blob_id"]]
            photos[p["photo_id"]] = {"photo_id": p["photo_id"], "width": p["width"], "height": p["height"], "taken_at": p["taken_at"],
                                     "sha256": b["sha256"], "bytes": b["bytes"], "tracking": p.get("tracking"), "has_pose": "pose_job_from_camera" in p,
                                     "url": _url(jid, b["sha256"], "image/jpeg", f"{p['photo_id']}.jpg")}
        notes = []
        for n in m["notes"]:
            o = {"note_id": n["note_id"], "kind": n["kind"], "text": n.get("text"), "transcript": n.get("transcript"),
                 "transcript_status": "unverified" if n["kind"] == "voice" else None, "anchor": n.get("anchor"), "created_at": n["created_at"]}
            if n["kind"] == "voice":
                b = blobs[n["audio_blob_id"]]
                o["audio"] = {"sha256": b["sha256"], "media_type": b["media_type"], "url": _url(jid, b["sha256"], b["media_type"], f"{n['note_id']}.{EXT[b['media_type']]}")}
            notes.append(o)
        out.append({"capture_id": str(c["id"]), "created_by": c["created_by"], "device": m["device"], "started_at": m["started_at"],
                    "finalized_at": c["finalized_at"].isoformat(), "photos": list(photos.values()), "notes": notes,
                    "marked_features": m["marked_features"]})
    return {"job_id": str(jid), "your_roles": roles, "captures": out, "captures_in_progress": pending,
            "measurements": [{**x, "capture_id": x["capture_id"] and str(x["capture_id"]), "used_in_revision": x["id"] in used_ids,
                              "verified_at": x["verified_at"] and x["verified_at"].isoformat()} for x in meas]}


@router.post("/api/jobs/{job_id}/measurements/{measurement_id}/verification")
def verify_measurement(job_id: str, measurement_id: str, body: dict = Body(...), user=Depends(current_user)):
    """Shop lead marks a field measurement verified or rejected. A changed status makes any
    review that bound the old status stale, so the release gate re-checks it."""
    jid = _uuid(job_id)
    status = body.get("status")
    if status not in ("verified", "rejected", "unverified"):
        raise HTTPException(422, {"code": "INVALID_STATUS", "message": "status must be verified, rejected or unverified"})
    with db.pool().connection() as conn:
        require_role(conn, jid, user, "release")
        with conn.transaction():
            m = conn.execute("SELECT * FROM measurements WHERE job_id=%s AND id=%s FOR UPDATE", (jid, measurement_id)).fetchone()
            if not m:
                raise HTTPException(404, {"code": "NOT_FOUND", "message": "measurement not found"})
            conn.execute("""UPDATE measurements SET verification_status=%s, verified_by=%s, verified_at=now(), verification_note=%s
                            WHERE job_id=%s AND id=%s""", (status, user["id"], str(body.get("note", ""))[:1000] or None, jid, measurement_id))
            _event(conn, jid, user["id"], "measurement_verification", {"measurement_id": measurement_id, "from": m["verification_status"], "to": status})
    return {"measurement_id": measurement_id, "verification_status": status, "verified_by": user["id"]}
