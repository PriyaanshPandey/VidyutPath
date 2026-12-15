#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

PG_USER="${POSTGRES_USER:-urjax}"
PG_DB="${POSTGRES_DB:-urjax}"

cmd="${1:-}"
case "$cmd" in
  up)
    docker compose up -d
    ;;
  down)
    docker compose down
    ;;
  psql)
    docker compose exec postgis psql -U "$PG_USER" -d "$PG_DB"
    ;;
  migrate)
    alembic -c db/alembic.ini upgrade head
    ;;
  test)
    pytest -q tests/db
    ;;
  *)
    echo "Usage: $0 {up|down|psql|migrate|test}" >&2
    exit 1
    ;;
esac
