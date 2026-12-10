"""POST /api/jobs/{job}/prompt: sentence -> typed proposal. Never edits: the browser sends the proposal's
operations to the normal preview endpoint (source "prompt") and the user applies the preview."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from psycopg.types.json import Jsonb

from . import db
from .auth import current_user, require_role
from .main import _event, _revision_out, _uuid
from .pilot_gate import require_pilot_scope
from .prompt_provider import ProviderError, propose, provider_name

router = APIRouter()


@router.get("/api/prompt-provider")
def prompt_provider_status(user=Depends(current_user)):
    return {"provider": provider_name(), "enabled": provider_name() != "off"}


def _gather(job_id: str, body: dict, user: dict):
    jid = _uuid(job_id)
    text = body.get("text")
    if not isinstance(text, str) or not (1 <= len(text.strip()) <= 1000):
        raise HTTPException(422, {"code": "MISSING_FIELD", "message": "text (1-1000 characters) is required"})
    with db.pool().connection() as conn:
        require_role(conn, jid, user, "draft")
        if provider_name() not in ("off", "deterministic"):
            require_pilot_scope(conn, jid, "external_model")
        job = conn.execute("SELECT current_revision_id FROM jobs WHERE id=%s", (jid,)).fetchone()
        base = conn.execute("SELECT * FROM revisions WHERE id=%s AND job_id=%s", (_uuid(str(body.get("base_revision_id"))), jid)).fetchone()
        if not base:
            raise HTTPException(404, {"code": "NOT_FOUND", "message": "base revision not found in this job"})
        if base["id"] != job["current_revision_id"]:
            cur = conn.execute("SELECT * FROM revisions WHERE id=%s", (job["current_revision_id"],)).fetchone()
            raise HTTPException(409, {"code": "STALE_BASE", "message": f"r{base['number']} is no longer the current draft; ask again against r{cur['number']}",
                                      "current_revision": _revision_out(cur)})
        meas = conn.execute("SELECT id, label, entered_text, entered_unit, verification_status FROM measurements WHERE job_id=%s ORDER BY id", (jid,)).fetchall()
        caps = conn.execute("SELECT manifest FROM captures WHERE job_id=%s AND status='finalized' ORDER BY created_at", (jid,)).fetchall()
    notes = [n for c in caps for n in c["manifest"]["notes"]]
    return jid, text.strip(), base, meas, notes


@router.post("/api/jobs/{job_id}/prompt")
async def prompt(job_id: str, body: dict = Body(...), user=Depends(current_user)):
    if provider_name() == "off":
        raise HTTPException(503, {"code": "PROMPT_DISABLED", "message": "The prompt provider is switched off. Numeric editing is available."})
    jid, text, base, meas, notes = await run_in_threadpool(_gather, job_id, body, user)
    selected = body.get("selected_feature_id") if isinstance(body.get("selected_feature_id"), str) else None
    try:
        p = await run_in_threadpool(propose, text, base["part_definition"], selected, meas, notes)
    except ProviderError as e:
        raise HTTPException(503, {"code": "PROMPT_PROVIDER_ERROR", "message": str(e)})
    pid = uuid.uuid4()

    def save():
        with db.pool().connection() as conn, conn.transaction():
            conn.execute("""INSERT INTO prompt_requests (id, job_id, base_revision_id, user_id, text, selected_feature, provider, proposal)
                            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""", (pid, jid, base["id"], user["id"], text, selected, p["provider"], Jsonb(p)))
            _event(conn, jid, user["id"], "prompt_proposal", {"prompt_id": str(pid), "provider": p["provider"], "status": p["status"],
                                                              "ops": [o["op"] for o in p["operations"]]})
    await run_in_threadpool(save)
    return {"prompt_id": str(pid), "base_revision_id": str(base["id"]), **p}
