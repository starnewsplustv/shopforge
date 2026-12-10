# Operations guide (milestone 1)

## Start and stop

- Everything locally: `scripts/up.sh` (Ctrl-C stops API and worker). Postgres keeps running: `scripts/dev-db.sh stop`.
- Pilot server: `docker compose -f deploy/docker-compose.yml up -d`. Set `SHOPFORGE_DB_PASSWORD` and `SHOPFORGE_URL_SIGNING_KEY` in `deploy/.env` first.
- Worker only: `python -m shopforge_cad.worker` (forever) or `--drain` (process the queue and exit). Run more than one for throughput; they share the queue safely.

Worker settings: `SHOPFORGE_CAD_TIMEOUT_S` (60), `SHOPFORGE_CAD_MEM_MB` (2048 per child), `SHOPFORGE_CAD_WARM_POOL` (4). Health: `GET /api/healthz` shows queued and running builds.

## Back up and restore a job

Everything for a job is in Postgres plus `jobs/{job_id}/` under the object root.

```bash
pg_dump -h 127.0.0.1 -p 5433 -U shopforge -Fc shopforge > shopforge.dump
tar czf objects.tgz -C "$SHOPFORGE_OBJECT_ROOT" jobs/<job_id>
# restore
pg_restore -h 127.0.0.1 -p 5433 -U shopforge -d shopforge --clean shopforge.dump
tar xzf objects.tgz -C "$SHOPFORGE_OBJECT_ROOT"
```

Object files are named by SHA-256; check them with `sha256sum` against `artifacts.sha256`. A per-job export/import command is not built yet.

## Replay a failed or stuck build

A preview that failed in the kernel keeps its errors in `previews.errors`. To rebuild the same request:

```sql
UPDATE previews SET status='queued', errors='[]', build_result=NULL, artifact_manifest=NULL WHERE id='<preview_id>' AND status='failed';
UPDATE build_queue SET status='queued', attempts=0 WHERE preview_id='<preview_id>';
NOTIFY build_queue;
```

Items stuck in `running` (worker killed) are requeued automatically after 2× the timeout and given up after 3 attempts. Rebuilds are deterministic, so a replay produces the same file hashes. A failed release export: fix the cause, then POST `/api/revisions/{id}/releases` again with the **same** `request_key`. The same release row is re-queued; nothing partial was ever served.

## Prompt provider

There is no prompt provider in milestone 1. When it arrives (milestone 5) it will be off unless `SHOPFORGE_PROMPT_PROVIDER` is set; numeric editing never depends on it.
