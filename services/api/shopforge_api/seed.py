"""Seed dev users and the synthetic conveyor plate job.

    python -m shopforge_api.seed            # idempotent; prints the job id
Dev tokens (local only): dev-shop-lead, dev-fabricator, dev-tech, dev-outsider
"""
from __future__ import annotations

import json

import psycopg
from psycopg.rows import dict_row

from .auth import token_hash
from .config import DATABASE_URL, REPO_ROOT
from .main import create_job

DEV_USERS = [("shop-lead", "Synthetic shop lead"), ("fabricator", "Synthetic fabricator"), ("tech", "Synthetic field tech"), ("outsider", "Not on the job")]
FIXTURE = REPO_ROOT / "fixtures" / "conveyor" / "plate_300x140"
ASSET_LABEL = "SYNTHETIC conveyor pan mounting plate"


def seed(dsn: str = DATABASE_URL) -> str:
    with psycopg.connect(dsn, autocommit=True, row_factory=dict_row) as conn:
        for uid, name in DEV_USERS:
            conn.execute("INSERT INTO users (id, display_name, token_sha256) VALUES (%s,%s,%s) ON CONFLICT (id) DO NOTHING",
                         (uid, name, token_hash(f"dev-{uid}")))
        existing = conn.execute("SELECT id FROM jobs WHERE asset_label=%s", (ASSET_LABEL,)).fetchone()
        if existing:
            return str(existing["id"])
        job_id, _ = create_job(conn, "shop-lead", {
            "shop_id": "demo-shop", "site_id": "demo-site", "asset_label": ASSET_LABEL,
            "part_definition": json.loads((FIXTURE / "part_definition.json").read_text()),
            "measurements": json.loads((FIXTURE / "measurements.json").read_text()),
            "members": [{"user_id": "fabricator", "roles": ["view", "draft"]}, {"user_id": "tech", "roles": ["view", "capture"]}],
        })
        return job_id


if __name__ == "__main__":
    print(seed())
