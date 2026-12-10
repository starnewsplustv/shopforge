"""Lawless pilot (milestone 6): authorization records, shop-lead release checks, fit corrections,
and the pilot report that measures what the brief asks the pilot to track.

Nothing here changes geometry or releases. The report only reads what the other routes recorded:
captures (with how each value was entered), reviews, releases, alignment checks, release checks and
fit corrections. Run it on a synthetic job for a dry run; it says so.
"""
from __future__ import annotations

import datetime as dt
import math
import statistics
import uuid

from fastapi import APIRouter, Body, Depends, HTTPException
from psycopg.types.json import Jsonb

from . import db
from .auth import current_user, require_role
from .main import _event, _uuid
from .pilot_gate import SCOPES, active_scopes

router = APIRouter()
CHECK_KINDS = ("drawing_verified", "cut_import", "first_article")
FIT_ACTIONS = ("none", "shim", "redrill", "slot", "trim", "rebend", "remake", "other")


def _iso(t):
    return t and t.isoformat()


def _text(body, key, n, required=False):
    v = body.get(key)
    if v is None and not required:
        return None
    if not isinstance(v, str) or not v.strip() or len(v) > n:
        raise HTTPException(422, {"code": "INVALID_FIELD", "message": f"{key} must be text of 1-{n} characters"})
    return v.strip()


def _num(v, key):
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise HTTPException(422, {"code": "INVALID_FIELD", "message": f"{key} must be a number"})
    return float(v)


@router.post("/api/jobs/{job_id}/pilot-authorizations", status_code=201)
def record_authorization(job_id: str, body: dict = Body(...), user=Depends(current_user)):
    """Shop lead records that Lawless authorized the pilot on this job (who, which document, which scopes)."""
    jid = _uuid(job_id)
    scopes = body.get("scopes")
    if not isinstance(scopes, list) or not scopes or any(s not in SCOPES for s in scopes):
        raise HTTPException(422, {"code": "INVALID_FIELD", "message": f"scopes must be a non-empty list of {', '.join(SCOPES)}"})
    who, doc = _text(body, "authorized_by_name", 200, True), _text(body, "document_ref", 500, True)
    exp = body.get("expires_on")
    if exp is not None:
        try:
            exp = dt.date.fromisoformat(exp)
        except (TypeError, ValueError):
            raise HTTPException(422, {"code": "INVALID_FIELD", "message": "expires_on must be YYYY-MM-DD"})
    aid = uuid.uuid4()
    with db.pool().connection() as conn:
        require_role(conn, jid, user, "release")
        with conn.transaction():
            conn.execute("""INSERT INTO pilot_authorizations (id, job_id, authorized_by_name, document_ref, scopes, expires_on, recorded_by)
                            VALUES (%s,%s,%s,%s,%s,%s,%s)""", (aid, jid, who, doc, sorted(set(scopes)), exp, user["id"]))
            _event(conn, jid, user["id"], "pilot_authorized", {"authorization_id": str(aid), "scopes": sorted(set(scopes))})
        return {"authorization_id": str(aid), "active_scopes": sorted(active_scopes(conn, jid))}


@router.post("/api/jobs/{job_id}/pilot-authorizations/{auth_id}/revoke")
def revoke_authorization(job_id: str, auth_id: str, user=Depends(current_user)):
    jid = _uuid(job_id)
    with db.pool().connection() as conn:
        require_role(conn, jid, user, "release")
        with conn.transaction():
            r = conn.execute("""UPDATE pilot_authorizations SET revoked_at=coalesce(revoked_at, now()), revoked_by=coalesce(revoked_by, %s)
                                WHERE id=%s AND job_id=%s RETURNING id""", (user["id"], _uuid(auth_id), jid)).fetchone()
            if not r:
                raise HTTPException(404, {"code": "NOT_FOUND", "message": "authorization not found"})
            _event(conn, jid, user["id"], "pilot_authorization_revoked", {"authorization_id": auth_id})
        return {"authorization_id": auth_id, "active_scopes": sorted(active_scopes(conn, jid))}


@router.post("/api/releases/{release_id}/checks", status_code=201)
def record_release_check(release_id: str, body: dict = Body(...), user=Depends(current_user)):
    """Shop lead: drawing verified against the job, DXF imported into the cutting software, or first article measured."""
    kind, result = body.get("kind"), body.get("result")
    if kind not in CHECK_KINDS or result not in ("pass", "fail"):
        raise HTTPException(422, {"code": "INVALID_FIELD", "message": f"kind must be one of {', '.join(CHECK_KINDS)}; result pass or fail"})
    measured = body.get("measured", [])
    if not isinstance(measured, list) or len(measured) > 100:
        raise HTTPException(422, {"code": "INVALID_FIELD", "message": "measured must be a list"})
    rows = []
    for m in measured:
        if not isinstance(m, dict):
            raise HTTPException(422, {"code": "INVALID_FIELD", "message": "measured items are {label, expected_mm, measured_mm}"})
        exp_mm, got_mm = _num(m.get("expected_mm"), "expected_mm"), _num(m.get("measured_mm"), "measured_mm")
        rows.append({"label": _text(m, "label", 200, True), "expected_mm": exp_mm, "measured_mm": got_mm,
                     "diff_mm": None if exp_mm is None or got_mm is None else round(got_mm - exp_mm, 4)})
    tool, notes = _text(body, "tool", 200), _text(body, "notes", 2000)
    rid = _uuid(release_id)
    with db.pool().connection() as conn:
        rel = conn.execute("SELECT * FROM releases WHERE id=%s", (rid,)).fetchone()
        if not rel:
            raise HTTPException(404, {"code": "NOT_FOUND", "message": "release not found"})
        require_role(conn, rel["job_id"], user, "release")
        if rel["status"] != "published":
            raise HTTPException(409, {"code": "NOT_PUBLISHED", "message": "only a published packet can be checked"})
        cid = uuid.uuid4()
        with conn.transaction():
            conn.execute("""INSERT INTO release_checks (id, job_id, release_id, kind, result, tool, measured, notes, checked_by)
                            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""", (cid, rel["job_id"], rid, kind, result, tool, Jsonb(rows), notes, user["id"]))
            _event(conn, rel["job_id"], user["id"], "release_check", {"check_id": str(cid), "release_id": release_id, "kind": kind, "result": result})
    return {"check_id": str(cid), "release_id": release_id, "kind": kind, "result": result, "measured": rows}


@router.post("/api/jobs/{job_id}/fit-corrections", status_code=201)
def record_fit_correction(job_id: str, body: dict = Body(...), user=Depends(current_user)):
    """What had to change when the part went in. Record action 'none' for a clean fit, so it counts."""
    jid = _uuid(job_id)
    action = body.get("action")
    if action not in FIT_ACTIONS:
        raise HTTPException(422, {"code": "INVALID_FIELD", "message": f"action must be one of {', '.join(FIT_ACTIONS)}"})
    feature, delta = _text(body, "feature_id", 64), _num(body.get("delta_mm"), "delta_mm")
    if action == "none" and (feature or delta is not None):
        raise HTTPException(422, {"code": "INVALID_FIELD", "message": "a clean fit ('none') has no feature or delta"})
    notes = _text(body, "notes", 2000)
    with db.pool().connection() as conn:
        roles = require_role(conn, jid, user, "view")
        if not ({"capture", "release"} & set(roles)):
            raise HTTPException(403, {"code": "FORBIDDEN", "message": "requires the capture or release role on this job"})
        rel = conn.execute("SELECT id FROM releases WHERE id=%s AND job_id=%s AND status='published'", (_uuid(str(body.get("release_id"))), jid)).fetchone()
        if not rel:
            raise HTTPException(404, {"code": "NOT_FOUND", "message": "published release not found on this job"})
        if feature:
            rev = conn.execute("SELECT v.part_definition FROM releases r JOIN revisions v ON v.id=r.revision_id WHERE r.id=%s", (rel["id"],)).fetchone()
            if feature not in {f["id"] for f in rev["part_definition"]["features"]}:
                raise HTTPException(422, {"code": "UNKNOWN_FEATURE", "message": f"{feature} is not a feature of the released revision"})
        fid = uuid.uuid4()
        with conn.transaction():
            conn.execute("""INSERT INTO fit_corrections (id, job_id, release_id, feature_id, action, delta_mm, notes, reported_by)
                            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""", (fid, jid, rel["id"], feature, action, delta, notes, user["id"]))
            _event(conn, jid, user["id"], "fit_correction", {"id": str(fid), "action": action})
    return {"id": str(fid), "release_id": str(rel["id"]), "action": action, "feature_id": feature, "delta_mm": delta}


def _median(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.median(xs), 3) if xs else None


@router.get("/api/jobs/{job_id}/pilot-report")
def pilot_report(job_id: str, user=Depends(current_user)):
    jid = _uuid(job_id)
    with db.pool().connection() as conn:
        require_role(conn, jid, user, "view")
        job = conn.execute("SELECT * FROM jobs WHERE id=%s", (jid,)).fetchone()
        auths = conn.execute("SELECT * FROM pilot_authorizations WHERE job_id=%s ORDER BY created_at", (jid,)).fetchall()
        scopes = active_scopes(conn, jid)
        caps = conn.execute("SELECT id, created_by, created_at, finalized_at, status FROM captures WHERE job_id=%s ORDER BY created_at", (jid,)).fetchall()
        meas = conn.execute("""SELECT id, author, capture_id, entry_method, entry_seconds, entry_edits, verification_status
                               FROM measurements WHERE job_id=%s AND capture_id IS NOT NULL ORDER BY id""", (jid,)).fetchall()
        reviews = conn.execute("SELECT revision_id, reviewer, created_at FROM revision_reviews WHERE job_id=%s ORDER BY created_at", (jid,)).fetchall()
        rels = conn.execute("""SELECT r.id, r.status, r.published_at, r.superseded_by, v.number FROM releases r JOIN revisions v ON v.id=r.revision_id
                               WHERE r.job_id=%s ORDER BY r.created_at""", (jid,)).fetchall()
        checks = conn.execute("""SELECT a.*, v.number AS revision_number FROM alignment_checks a JOIN revisions v ON v.id=a.revision_id
                                 WHERE a.job_id=%s ORDER BY a.observed_at""", (jid,)).fetchall()
        rchecks = conn.execute("SELECT * FROM release_checks WHERE job_id=%s ORDER BY created_at", (jid,)).fetchall()
        fits = conn.execute("SELECT * FROM fit_corrections WHERE job_id=%s ORDER BY created_at", (jid,)).fetchall()

    first_cap = caps[0] if caps else None
    published = [r for r in rels if r["status"] == "published"]
    first_pub = next((r for r in published if first_cap and r["published_at"] >= first_cap["created_at"]), None)
    m2p = (first_pub["published_at"] - first_cap["created_at"]).total_seconds() / 60 if first_cap and first_pub else None
    timeline = {"first_capture_started": _iso(first_cap and first_cap["created_at"]),
                "first_capture_synced": _iso(first_cap and first_cap["finalized_at"]),
                "first_review": _iso(reviews[0]["created_at"] if reviews else None),
                "first_packet_published": _iso(first_pub and first_pub["published_at"]),
                "first_packet_revision": first_pub and first_pub["number"],
                "measure_to_packet_minutes": None if m2p is None else round(m2p, 1)}

    entry = {}
    for method in ("typed", "voice_assisted", None):
        ms = [m for m in meas if m["entry_method"] == method]
        if not ms:
            continue
        entry[method or "not_recorded"] = {
            "values": len(ms), "median_seconds": _median([m["entry_seconds"] for m in ms]),
            "median_edits_before_confirm": _median([m["entry_edits"] for m in ms]),
            "verified": sum(m["verification_status"] == "verified" for m in ms),
            "rejected_by_shop_lead": sum(m["verification_status"] == "rejected" for m in ms),
            "unverified": sum(m["verification_status"] == "unverified" for m in ms)}

    capture_authors = {c["created_by"] for c in caps}
    by_user = {}
    for c in checks:
        u = by_user.setdefault(c["user_id"], {"checks": 0, "verified": 0, "unverified": 0, "manual": 0, "devices": set(),
                                             "captured_this_job": c["user_id"] in capture_authors, "worst_mm": [], "acquire_ms": []})
        u["checks"] += 1
        u[c["status"].lower()] += 1
        u["devices"].add(c["device_model"])
        u["worst_mm"].append(max((r["error_mm"] for r in c["residuals"]), default=None))
        u["acquire_ms"].append(c["time_to_acquire_ms"])
    ar_users = {k: {**{x: v[x] for x in ("checks", "verified", "unverified", "manual", "captured_this_job")}, "devices": sorted(v["devices"]),
                    "median_worst_error_mm": _median(v["worst_mm"]), "median_time_to_acquire_ms": _median(v["acquire_ms"])}
                for k, v in by_user.items()}
    second_tech = [k for k, v in ar_users.items() if not v["captured_this_job"] and v["verified"] > 0]

    current_rel = next((r for r in published if r["superseded_by"] is None), None)
    rc_current = [c for c in rchecks if current_rel and c["release_id"] == current_rel["id"]]

    def passed(kind):
        return any(c["kind"] == kind and c["result"] == "pass" for c in rc_current)

    used_methods = {m["entry_method"] for m in meas} - {None}
    criteria = [
        ("Lawless authorization on file (capture and release)", (not job["is_synthetic"]) and {"capture", "release"} <= scopes,
         "synthetic dry run: no real data" if job["is_synthetic"] else ", ".join(sorted(scopes)) or "none"),
        ("Field capture synced", any(c["status"] == "finalized" for c in caps), f"{sum(c['status'] == 'finalized' for c in caps)} finalized"),
        ("Field measurements verified by the shop lead", bool(meas) and all(m["verification_status"] == "verified" for m in meas),
         f"{sum(m['verification_status'] == 'verified' for m in meas)}/{len(meas)} verified"),
        ("Pan packet released", current_rel is not None, current_rel and f"r{current_rel['number']}"),
        ("Shop lead verified the drawing", passed("drawing_verified"), None),
        ("DXF imported into the cutting software", passed("cut_import"), ", ".join(sorted({c["tool"] for c in rc_current if c["kind"] == "cut_import" and c["tool"]})) or None),
        ("Typed and voice-assisted entry both used", used_methods == {"typed", "voice_assisted"}, ", ".join(sorted(used_methods)) or "not recorded"),
        ("Second technician verified the overlay", bool(second_tech), ", ".join(second_tech) or None),
        ("Fit result recorded (corrections or a clean fit)", bool(fits), f"{len(fits)} recorded"),
        ("Measure-to-packet time measured", m2p is not None, None if m2p is None else f"{timeline['measure_to_packet_minutes']} min"),
    ]
    return {
        "job": {"id": str(jid), "asset_label": job["asset_label"], "is_synthetic": job["is_synthetic"],
                "kind": "SYNTHETIC DRY RUN" if job["is_synthetic"] else "PILOT"},
        "authorizations": [{"id": str(a["id"]), "authorized_by_name": a["authorized_by_name"], "document_ref": a["document_ref"],
                            "scopes": a["scopes"], "expires_on": a["expires_on"] and a["expires_on"].isoformat(),
                            "revoked": a["revoked_at"] is not None} for a in auths],
        "active_scopes": sorted(scopes),
        "timeline": timeline,
        "entry_comparison": entry,
        "ar": {"checks": len(checks), "by_user": ar_users, "second_technician_verified": second_tech,
               "failed_or_unverified": [{"user_id": c["user_id"], "device_model": c["device_model"], "status": c["status"], "reasons": c["reasons"]}
                                        for c in checks if c["status"] != "VERIFIED"]},
        "release_checks": [{"release_id": str(c["release_id"]), "kind": c["kind"], "result": c["result"], "tool": c["tool"],
                            "measured": c["measured"], "notes": c["notes"], "checked_by": c["checked_by"], "at": c["created_at"].isoformat()} for c in rchecks],
        "fit_corrections": [{"release_id": str(f["release_id"]), "action": f["action"], "feature_id": f["feature_id"], "delta_mm": f["delta_mm"],
                             "notes": f["notes"], "reported_by": f["reported_by"], "at": f["created_at"].isoformat()} for f in fits],
        "criteria": [{"item": i, "met": bool(m), "evidence": e} for i, m, e in criteria],
    }
