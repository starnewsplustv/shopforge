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

## Prompt provider (milestone 5)

Typed commands ("make it 360 mm wide, keep the left edge") are turned into the same operations a direct numeric edit makes. The provider only proposes; every proposal is checked against `prompt_proposal.v1.json` (which reuses `operation.v1.json`), then goes through the normal preview, and a person still presses Apply. Release stays a separate, authenticated action that no prompt can trigger.

| `SHOPFORGE_PROMPT_PROVIDER` | What happens |
|---|---|
| `deterministic` (default) | Built-in offline parser. No network. Used by CI and the demos. |
| `anthropic` | Claude via the Anthropic API. Needs `ANTHROPIC_API_KEY`. Model is `SHOPFORGE_PROMPT_MODEL` (default `claude-opus-5-5`). |
| `off` | The command box is hidden; `POST /api/jobs/{job}/prompt` returns 503 `PROMPT_DISABLED`. |

**To disable the prompt provider:** set `SHOPFORGE_PROMPT_PROVIDER=off` and restart the API (`scripts/up.sh`). Nothing else changes: the numeric edit form, preview, apply, review and release work exactly as before, because none of them call the provider. Check with `curl -H "Authorization: Bearer <token>" :8000/api/prompt-provider` which should answer `{"provider":"off","enabled":false}`.

What is sent to Claude when `anthropic` is on: the command text, the part kind, the ids of features that exist on the part with their current values, which of them are locked, the selected feature id, material, bend recipe id, permitted operation names, units, and the id, label, entered value and verification status of each field measurement on the job. Capture note text is sent only inside `<capture_note>` tags marked as data. Photos, user names, customer names and file bytes are not sent. The request text is stored in `prompt_requests`; the event log records only that a prompt ran.

If the provider errors, times out or returns something that does not validate, the command box shows a rejected proposal with the reason, and nothing is previewed.

## Pilot authorization (milestone 6)

A real job (not synthetic) refuses field captures, releases and Claude prompts with 403 `PILOT_NOT_AUTHORIZED` until a shop lead records Lawless's go-ahead:

```
curl -X POST -H "Authorization: Bearer <shop-lead token>" -H "Content-Type: application/json" \
  :8000/api/jobs/<job>/pilot-authorizations \
  -d '{"authorized_by_name": "<name at Lawless>", "document_ref": "<where the signed letter is>", "scopes": ["capture", "release"], "expires_on": "2027-03-31"}'
```

Add `external_model` to the scopes only if Lawless agreed that job text may go to Claude. To stop the pilot on a job, revoke: `POST /api/jobs/<job>/pilot-authorizations/<id>/revoke`. Already-synced captures and released packets stay; new ones are refused. The runbook is `docs/pilot.md`.

