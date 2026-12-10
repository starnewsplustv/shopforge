"""Pilot gate: a real (non-synthetic) job takes field captures, releases or external-model prompts
only while an unrevoked, unexpired pilot authorization covers that scope. Synthetic demo jobs are
not gated. Recording the authorization is a release-role action (see pilot.py)."""
from __future__ import annotations

from fastapi import HTTPException

SCOPES = ("capture", "release", "external_model")


def active_scopes(conn, job_id) -> set[str]:
    rows = conn.execute("""SELECT scopes FROM pilot_authorizations WHERE job_id=%s AND revoked_at IS NULL
                           AND (expires_on IS NULL OR expires_on >= current_date)""", (job_id,)).fetchall()
    return {s for r in rows for s in r["scopes"]}


def require_pilot_scope(conn, job_id, scope: str) -> None:
    job = conn.execute("SELECT is_synthetic FROM jobs WHERE id=%s", (job_id,)).fetchone()
    if job is None or job["is_synthetic"]:
        return
    if scope not in active_scopes(conn, job_id):
        raise HTTPException(403, {"code": "PILOT_NOT_AUTHORIZED",
                                  "message": f"this is a real customer job; record a pilot authorization covering '{scope}' before continuing",
                                  "scope": scope})
