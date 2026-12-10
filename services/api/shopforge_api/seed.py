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

DEV_USERS = [("shop-lead", "Synthetic shop lead"), ("fabricator", "Synthetic fabricator"), ("tech", "Synthetic field tech"), ("tech2", "Synthetic second field tech"), ("outsider", "Not on the job")]
FIXTURES = REPO_ROOT / "fixtures"
JOBS = [("plate_300x140", "SYNTHETIC conveyor pan mounting plate"), ("pan_400x250", "SYNTHETIC conveyor drip pan")]
ASSET_LABEL = JOBS[0][1]


def seed(dsn: str = DATABASE_URL, jobs: list[str] | None = None) -> str:
    """Seed users, recipes and synthetic demo jobs. Returns the first job's id."""
    from psycopg.types.json import Jsonb
    ids = []
    with psycopg.connect(dsn, autocommit=True, row_factory=dict_row) as conn:
        for uid, name in DEV_USERS:
            conn.execute("INSERT INTO users (id, display_name, token_sha256) VALUES (%s,%s,%s) ON CONFLICT (id) DO NOTHING",
                         (uid, name, token_hash(f"dev-{uid}")))
        for f in sorted((FIXTURES / "recipes").glob("*.json")):
            r = json.loads(f.read_text())
            conn.execute("INSERT INTO bend_recipes (id, version, status, body) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                         (r["id"], r["version"], r["status"], Jsonb(r)))
        for fixture, label in JOBS:
            if jobs is not None and fixture not in jobs:
                continue
            existing = conn.execute("SELECT id FROM jobs WHERE asset_label=%s", (label,)).fetchone()
            if existing:
                ids.append(str(existing["id"])); continue
            d = FIXTURES / "conveyor" / fixture
            job_id, _ = create_job(conn, "shop-lead", {
                "shop_id": "demo-shop", "site_id": "demo-site", "asset_label": label, "is_synthetic": True,
                "part_definition": json.loads((d / "part_definition.json").read_text()),
                "measurements": json.loads((d / "measurements.json").read_text()),
                "members": [{"user_id": "fabricator", "roles": ["view", "draft"]}, {"user_id": "tech", "roles": ["view", "capture"]},
                            {"user_id": "tech2", "roles": ["view", "capture"]}],
            })
            ids.append(job_id)
    return ids[0]


if __name__ == "__main__":
    print(seed())
