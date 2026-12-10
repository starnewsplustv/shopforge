"""AR return visits (milestone 4): job marker + independent reference points, the AR package a phone
loads for a revision, and the alignment-check log.

The server re-derives each check's status from the residuals, sightings, drift and tracking the phone
reports, against the job's thresholds; a phone cannot mark an overlay verified on its own say-so.
AR thresholds are preview gates and are never used as fabrication tolerances.
"""
from __future__ import annotations

import math
import uuid

from fastapi import APIRouter, Body, Depends, HTTPException
from psycopg.types.json import Jsonb

from . import db
from .auth import current_user, require_role, sign_download
from .main import _event, _uuid

router = APIRouter()
MIN_SIGHTINGS, DRIFT_MM, DRIFT_DEG = 3, 5.0, 1.0
FRAME_DOC = ("Column-major 4x4, column vectors. Job frame mm Z-up. T_session_from_job = T_session_from_image x C x T_marker_from_job, "
             "C = (x,y,z)mm -> (x,z,-y)m. GLB vertices are C x p_job; GLB model matrix = T_session_from_job x inv(C).")


def _rigid_ok(m: list) -> bool:
    if not (isinstance(m, list) and len(m) == 16 and all(isinstance(v, (int, float)) and math.isfinite(v) for v in m)):
        return False
    r = [[m[c * 4 + rr] for c in range(3)] for rr in range(3)]
    for i in range(3):
        for j in range(3):
            dot = sum(r[k][i] * r[k][j] for k in range(3))
            if abs(dot - (1.0 if i == j else 0.0)) > 1e-6:
                return False
    det = (r[0][0] * (r[1][1] * r[2][2] - r[1][2] * r[2][1]) - r[0][1] * (r[1][0] * r[2][2] - r[1][2] * r[2][0])
           + r[0][2] * (r[1][0] * r[2][1] - r[1][1] * r[2][0]))
    return abs(det - 1) < 1e-6 and m[3] == m[7] == m[11] == 0 and m[15] == 1


def _marker_out(m: dict) -> dict:
    return {"marker_id": m["marker_id"], "version": m["version"], "type": m["marker_type"], "size_mm": m["size_mm"],
            "marker_from_job": m["marker_from_job"], "placement_note": m["placement_note"], "reference_points": m["reference_points"],
            "residual_threshold_mm": m["residual_threshold_mm"], "created_by": m["created_by"], "created_at": m["created_at"].isoformat()}


@router.put("/api/jobs/{job_id}/markers/{marker_id}", status_code=201)
def define_marker(job_id: str, marker_id: str, body: dict = Body(...), user=Depends(current_user)):
    """Set (or re-set after the marker had to move) the job origin on the machine."""
    jid = _uuid(job_id)
    errs = []
    if body.get("type") not in ("apriltag_36h11", "arcore_augmented_image"):
        errs.append("type must be apriltag_36h11 or arcore_augmented_image")
    if not (isinstance(body.get("size_mm"), (int, float)) and body["size_mm"] > 0):
        errs.append("size_mm must be positive")
    if not _rigid_ok(body.get("marker_from_job")):
        errs.append("marker_from_job must be a rigid column-major 4x4 (orthonormal rotation, det +1, translation in mm)")
    refs = body.get("reference_points")
    if not isinstance(refs, list) or len(refs) < 1:
        errs.append("at least one independent reference point is required")
    else:
        ids = set()
        for r in refs:
            if not (isinstance(r, dict) and isinstance(r.get("id"), str) and isinstance(r.get("label"), str)
                    and isinstance(r.get("job_mm"), list) and len(r["job_mm"]) == 3 and all(isinstance(v, (int, float)) for v in r["job_mm"])):
                errs.append(f"bad reference point {r!r:.80}")
            elif r["id"] in ids:
                errs.append(f"duplicate reference {r['id']}")
            else:
                ids.add(r["id"])
    thr = body.get("residual_threshold_mm", 10)
    if not (isinstance(thr, (int, float)) and 0 < thr <= 100):
        errs.append("residual_threshold_mm must be in (0, 100]")
    if errs:
        raise HTTPException(422, {"code": "INVALID_MARKER", "errors": [{"code": "INVALID_MARKER", "message": e} for e in errs]})
    with db.pool().connection() as conn:
        require_role(conn, jid, user, "capture")
        with conn.transaction():
            conn.execute("SELECT id FROM jobs WHERE id=%s FOR UPDATE", (jid,))
            v = conn.execute("SELECT coalesce(max(version), 0) + 1 AS v FROM job_markers WHERE job_id=%s AND marker_id=%s", (jid, marker_id)).fetchone()["v"]
            conn.execute("""INSERT INTO job_markers (job_id, marker_id, version, marker_type, size_mm, marker_from_job, placement_note, reference_points,
                              residual_threshold_mm, created_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                         (jid, marker_id, v, body["type"], body["size_mm"], [float(x) for x in body["marker_from_job"]], str(body.get("placement_note", ""))[:1000],
                          Jsonb([{"id": r["id"], "label": r["label"], "job_mm": r["job_mm"], "source_type": r.get("source_type", "manual_tape")} for r in refs]),
                          thr, user["id"]))
            _event(conn, jid, user["id"], "marker_defined", {"marker_id": marker_id, "version": v, "references": len(refs)})
            m = conn.execute("SELECT * FROM job_markers WHERE job_id=%s AND marker_id=%s AND version=%s", (jid, marker_id, v)).fetchone()
    return _marker_out(m)


def _current_marker(conn, jid):
    return conn.execute("SELECT DISTINCT ON (marker_id) * FROM job_markers WHERE job_id=%s ORDER BY marker_id, version DESC", (jid,)).fetchall()


@router.get("/api/jobs/{job_id}/ar-package")
def ar_package(job_id: str, revision_id: str | None = None, user=Depends(current_user)):
    """What a phone downloads for a return visit: the revision's display mesh, its state, the marker and
    reference points, thresholds and frame convention. Defaults to the current released revision, else the draft."""
    jid = _uuid(job_id)
    with db.pool().connection() as conn:
        require_role(conn, jid, user, "view")
        if revision_id:
            rev = conn.execute("SELECT * FROM revisions WHERE id=%s AND job_id=%s", (_uuid(revision_id), jid)).fetchone()
        else:
            rev = conn.execute("""SELECT v.* FROM releases r JOIN revisions v ON v.id=r.revision_id
                                  WHERE r.job_id=%s AND r.status='published' AND r.superseded_by IS NULL""", (jid,)).fetchone()
            if not rev:
                rev = conn.execute("SELECT v.* FROM jobs j JOIN revisions v ON v.id=j.current_revision_id WHERE j.id=%s", (jid,)).fetchone()
        if not rev:
            raise HTTPException(404, {"code": "NOT_FOUND", "message": "revision not found"})
        markers = _current_marker(conn, jid)
        notes = conn.execute("""SELECT label, entered_text, entered_unit, normalized_mm, verification_status FROM measurements
                                WHERE job_id=%s AND id = ANY(%s) ORDER BY id""", (jid, rev["measurement_ids"])).fetchall()
        last_sync = conn.execute("SELECT max(finalized_at) AS t FROM captures WHERE job_id=%s", (jid,)).fetchone()["t"]
    glb = rev["artifact_manifest"].get("glb")
    if not glb:
        raise HTTPException(409, {"code": "NO_MESH", "message": "revision has no display mesh"})
    token, exp = sign_download(str(jid), glb["sha256"], f"r{rev['number']}.glb", glb["media_type"])
    return {"job_id": str(jid), "revision": {"id": str(rev["id"]), "number": rev["number"], "state": rev["state"],
                                               "label": f"r{rev['number']} {rev['state']}" + ("" if rev["state"] == "released" else " (not a released packet)")},
            "glb": {"url": f"/api/files/{token}", "sha256": glb["sha256"], "expires_at": exp},
            "selection_map": rev["build_result"].get("selection_map"),
            "markers": [_marker_out(m) for m in markers], "frame_convention": FRAME_DOC,
            "gates": {"min_sightings": MIN_SIGHTINGS, "drift_mm": DRIFT_MM, "drift_deg": DRIFT_DEG,
                      "note": "AR preview gates only. Hand-measured dimensions and approved drawings govern fabrication."},
            "installation_notes": [{"label": n["label"], "value": f"{n['entered_text']} {n['entered_unit']}", "mm": n["normalized_mm"],
                                    "status": n["verification_status"]} for n in notes],
            "last_capture_sync": last_sync and last_sync.isoformat()}


def derive_status(mode, tracking, sightings, drift_mm, drift_deg, residuals, threshold) -> tuple[str, list[str]]:
    reasons = []
    if mode == "manual":
        reasons.append("manual alignment: for discussion only")
    if tracking != "NORMAL":
        reasons.append(f"tracking {tracking}")
    if mode == "marker" and sightings < MIN_SIGHTINGS:
        reasons.append(f"marker seen {sightings}x, need {MIN_SIGHTINGS}")
    if drift_mm > DRIFT_MM or drift_deg > DRIFT_DEG:
        reasons.append(f"marker sightings disagree by {drift_mm:.1f} mm / {drift_deg:.2f} deg")
    if not residuals:
        reasons.append("no independent reference point checked")
    for r in residuals:
        if r["error_mm"] > threshold:
            reasons.append(f"reference {r['reference_id']} off by {r['error_mm']:.1f} mm (limit {threshold:g})")
    return ("MANUAL" if mode == "manual" else "VERIFIED" if not reasons else "UNVERIFIED"), reasons


def _check_out(c: dict) -> dict:
    return {**{k: c[k] for k in ("marker_id", "marker_version", "device_id", "device_model", "user_id", "mode", "tracking", "sightings",
                                 "drift_mm", "drift_deg", "residuals", "status", "reasons", "time_to_acquire_ms")},
            "id": str(c["id"]), "revision_id": str(c["revision_id"]), "revision_number": c.get("revision_number"),
            "observed_at": c["observed_at"].isoformat(), "max_error_mm": max((r["error_mm"] for r in c["residuals"]), default=None)}


@router.post("/api/jobs/{job_id}/alignment-checks")
def post_alignment_check(job_id: str, body: dict = Body(...), user=Depends(current_user)):
    jid = _uuid(job_id)
    try:
        cid = uuid.UUID(str(body["check_id"]))
        mode, tracking = body["mode"], body["tracking"]
        assert mode in ("marker", "manual") and tracking in ("NORMAL", "LIMITED", "NONE")
        residuals = [{"reference_id": str(r["reference_id"]), "error_mm": float(r["error_mm"])} for r in body["residuals"]]
        sightings, drift_mm, drift_deg = int(body["sightings"]), float(body["drift_mm"]), float(body["drift_deg"])
        dev = body["device"]
        assert all(math.isfinite(r["error_mm"]) and r["error_mm"] >= 0 for r in residuals)
    except (KeyError, ValueError, TypeError, AssertionError):
        raise HTTPException(422, {"code": "INVALID_CHECK", "message": "check_id, mode, tracking, sightings, drift_mm, drift_deg, residuals, device are required"})
    with db.pool().connection() as conn:
        require_role(conn, jid, user, "capture")
        dup = conn.execute("SELECT * FROM alignment_checks WHERE id=%s", (cid,)).fetchone()
        if dup:
            return {**_check_out(dup), "idempotent_replay": True}
        rev = conn.execute("SELECT id FROM revisions WHERE id=%s AND job_id=%s", (_uuid(str(body.get("revision_id"))), jid)).fetchone()
        mk = conn.execute("SELECT * FROM job_markers WHERE job_id=%s AND marker_id=%s AND version=%s",
                          (jid, str(body.get("marker_id")), int(body.get("marker_version", 0)))).fetchone()
        if not rev or not mk:
            raise HTTPException(404, {"code": "NOT_FOUND", "message": "revision or marker version not found on this job"})
        known = {r["id"] for r in mk["reference_points"]}
        if any(r["reference_id"] not in known for r in residuals):
            raise HTTPException(422, {"code": "UNKNOWN_REFERENCE", "message": "residual for a reference point this marker version does not define"})
        status, reasons = derive_status(mode, tracking, sightings, drift_mm, drift_deg, residuals, mk["residual_threshold_mm"])
        with conn.transaction():
            conn.execute("""INSERT INTO alignment_checks (id, job_id, revision_id, marker_id, marker_version, device_id, device_model, user_id, mode, tracking,
                              sightings, drift_mm, drift_deg, residuals, status, reasons, time_to_acquire_ms, observed_at)
                            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,coalesce(%s::timestamptz, now()))""",
                         (cid, jid, rev["id"], mk["marker_id"], mk["version"], str(dev.get("id"))[:100], str(dev.get("model"))[:100], user["id"], mode, tracking,
                          sightings, drift_mm, drift_deg, Jsonb(residuals), status, Jsonb(reasons), body.get("time_to_acquire_ms"), body.get("observed_at")))
            _event(conn, jid, user["id"], "alignment_check", {"check_id": str(cid), "status": status, "device_id": str(dev.get("id"))[:100],
                                                              "max_error_mm": max((r["error_mm"] for r in residuals), default=None)})
        c = conn.execute("SELECT * FROM alignment_checks WHERE id=%s", (cid,)).fetchone()
    out = _check_out(c)
    if body.get("status") and body["status"] != status:
        out["client_status_overridden"] = body["status"]
    return {**out, "idempotent_replay": False}


@router.get("/api/jobs/{job_id}/alignment-checks")
def list_alignment_checks(job_id: str, user=Depends(current_user)):
    jid = _uuid(job_id)
    with db.pool().connection() as conn:
        require_role(conn, jid, user, "view")
        rows = conn.execute("""SELECT c.*, v.number AS revision_number FROM alignment_checks c JOIN revisions v ON v.id=c.revision_id
                               WHERE c.job_id=%s ORDER BY c.observed_at, c.received_at""", (jid,)).fetchall()
        markers = _current_marker(conn, jid)
    return {"checks": [_check_out(r) for r in rows], "markers": [_marker_out(m) for m in markers]}
