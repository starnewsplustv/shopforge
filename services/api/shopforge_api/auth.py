"""Bearer-token auth and job-scoped authorization.

Milestone 1 uses opaque tokens stored as SHA-256 hashes (seeded dev users).
Swap in the shop's identity provider before the pilot; the role checks stay.
Non-members get 404 so job IDs do not leak; members without the role get 403.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

from fastapi import Depends, Header, HTTPException

from . import db
from .config import DOWNLOAD_URL_TTL_S, URL_SIGNING_KEY


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def current_user(authorization: str = Header(default="")) -> dict:
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, {"code": "UNAUTHENTICATED", "message": "missing bearer token"})
    with db.pool().connection() as conn:
        u = conn.execute("SELECT id, display_name FROM users WHERE token_sha256=%s", (token_hash(authorization[7:].strip()),)).fetchone()
    if not u:
        raise HTTPException(401, {"code": "UNAUTHENTICATED", "message": "unknown token"})
    return u


def require_role(conn, job_id, user: dict, role: str) -> list[str]:
    row = conn.execute("SELECT roles FROM job_members WHERE job_id=%s AND user_id=%s", (job_id, user["id"])).fetchone()
    if not row:
        raise HTTPException(404, {"code": "NOT_FOUND", "message": "job not found"})
    if role not in row["roles"]:
        raise HTTPException(403, {"code": "FORBIDDEN", "message": f"requires the {role} role on this job"})
    return row["roles"]


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def sign_download(job_id: str, sha256: str, filename: str, media_type: str, ttl_s: int = DOWNLOAD_URL_TTL_S) -> tuple[str, int]:
    exp = int(time.time()) + ttl_s
    payload = _b64(json.dumps({"j": job_id, "s": sha256, "f": filename, "m": media_type, "e": exp}, separators=(",", ":")).encode())
    sig = _b64(hmac.new(URL_SIGNING_KEY, payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}", exp


def verify_download(token: str) -> dict:
    try:
        payload, sig = token.split(".")
    except ValueError:
        raise HTTPException(403, {"code": "BAD_URL", "message": "malformed download token"})
    good = _b64(hmac.new(URL_SIGNING_KEY, payload.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(good, sig):
        raise HTTPException(403, {"code": "BAD_URL", "message": "invalid download signature"})
    data = json.loads(_unb64(payload))
    if data["e"] < time.time():
        raise HTTPException(403, {"code": "URL_EXPIRED", "message": "download link expired"})
    return data
