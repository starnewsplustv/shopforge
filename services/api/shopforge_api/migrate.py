"""Apply SQL migrations in order. Records applied files in schema_migrations.

    python -m shopforge_api.migrate [--reset]   (--reset drops everything; dev/test only)
"""
from __future__ import annotations

import sys

import psycopg

from .config import DATABASE_URL, MIGRATIONS


def migrate(dsn: str = DATABASE_URL, reset: bool = False) -> list[str]:
    applied = []
    with psycopg.connect(dsn, autocommit=True) as conn:
        if reset:
            conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())")
        done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
        for f in sorted(MIGRATIONS.glob("*.sql")):
            if f.name in done:
                continue
            with conn.transaction():
                conn.execute(f.read_text())
                conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (f.name,))
            applied.append(f.name)
    return applied


if __name__ == "__main__":
    print("applied:", migrate(reset="--reset" in sys.argv) or "nothing new")
