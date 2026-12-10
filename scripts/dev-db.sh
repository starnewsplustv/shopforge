#!/usr/bin/env bash
# Start a throwaway local PostgreSQL 16 for development and tests.
# Usage: scripts/dev-db.sh start|stop|status   (data in .pgdata, port 5433)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PGBIN="${PGBIN:-$(ls -d /usr/lib/postgresql/*/bin 2>/dev/null | sort -V | tail -1)}"
DATA="${SHOPFORGE_PGDATA:-$ROOT/.pgdata}"
PORT="${SHOPFORGE_PGPORT:-5433}"
AS=()
if [ "$(id -u)" = "0" ]; then AS=(runuser -u postgres --); fi
case "${1:-start}" in
  start)
    if [ ! -f "$DATA/PG_VERSION" ]; then
      mkdir -p "$DATA"; [ ${#AS[@]} -gt 0 ] && chown postgres "$DATA"
      "${AS[@]}" "$PGBIN/initdb" -D "$DATA" -U shopforge --auth=trust -E UTF8 >/dev/null
    fi
    if ! "${AS[@]}" "$PGBIN/pg_ctl" -D "$DATA" status >/dev/null 2>&1; then
      "${AS[@]}" "$PGBIN/pg_ctl" -D "$DATA" -l "$DATA/server.log" -o "-p $PORT -k /tmp -c listen_addresses=127.0.0.1" -w start >/dev/null
    fi
    for db in shopforge shopforge_test; do
      psql -h 127.0.0.1 -p "$PORT" -U shopforge -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='$db'" | grep -q 1 \
        || psql -h 127.0.0.1 -p "$PORT" -U shopforge -d postgres -qc "CREATE DATABASE $db"
    done
    echo "postgresql://shopforge@127.0.0.1:$PORT/shopforge" ;;
  stop) "${AS[@]}" "$PGBIN/pg_ctl" -D "$DATA" -m fast stop ;;
  status) "${AS[@]}" "$PGBIN/pg_ctl" -D "$DATA" status ;;
esac
