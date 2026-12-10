#!/usr/bin/env bash
# One-command local launch: Postgres, migrations, seed, CAD worker, API + built web app.
#   scripts/up.sh            -> http://127.0.0.1:8000  (Ctrl-C stops everything)
#   SHOPFORGE_RESET=1 scripts/up.sh   wipes the dev database and objects first
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PY="$ROOT/.venv/bin/python"
export SHOPFORGE_DATABASE_URL="${SHOPFORGE_DATABASE_URL:-$(scripts/dev-db.sh start)}"
# SHOPFORGE_ALLOW_FAULT_INJECTION=1 lets a release request_key starting "inject-pdf-failure" fail its first export (demo/test only).
export SHOPFORGE_OBJECT_ROOT="${SHOPFORGE_OBJECT_ROOT:-$ROOT/var/objects}"
mkdir -p var/log
if [ "${SHOPFORGE_RESET:-0}" = "1" ]; then rm -rf "$SHOPFORGE_OBJECT_ROOT"; "$PY" -m shopforge_api.migrate --reset; else "$PY" -m shopforge_api.migrate; fi
JOB=$("$PY" -m shopforge_api.seed)
[ -d apps/web/dist ] && [ "${SHOPFORGE_SKIP_WEB_BUILD:-0}" = "1" ] || (cd apps/web && npm run -s build >/dev/null)
"$PY" -m shopforge_cad.worker >var/log/worker.log 2>&1 &
WORKER=$!
trap 'kill $WORKER 2>/dev/null || true' EXIT
echo "seeded job $JOB"
echo "open http://127.0.0.1:${PORT:-8000}/?job=$JOB  (dev tokens: dev-fabricator, dev-shop-lead, dev-tech, dev-outsider)"
exec "$PY" -m uvicorn shopforge_api.main:app --host 127.0.0.1 --port "${PORT:-8000}" --log-level warning
