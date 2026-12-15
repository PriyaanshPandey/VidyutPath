#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

NO_SERVER=0
for arg in "$@"; do
  if [[ "$arg" == "--no-server" ]]; then
    NO_SERVER=1
  fi
done

export PYTHONPATH="$REPO_ROOT:${PYTHONPATH:-}"
PYTHON_BIN="${PYTHON:-python}"

if [[ ! -f ".env" && -f ".env.example" ]]; then
  echo "[demo] .env not found; copying .env.example -> .env"
  cp .env.example .env
fi

if [[ -f ".env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

PG_USER="${POSTGRES_USER:-urjax}"
PG_DB="${POSTGRES_DB:-urjax}"

echo "[1/7] Starting PostGIS Docker container..."
docker compose up -d postgis

echo "[2/7] Waiting for PostGIS healthcheck..."
READY=0
for _ in $(seq 1 30); do
  if docker compose exec -T postgis pg_isready -U "$PG_USER" -d "$PG_DB" >/dev/null 2>&1; then
    READY=1
    break
  fi
  sleep 2
done
if [[ "$READY" -ne 1 ]]; then
  echo "PostGIS did not become ready in time." >&2
  exit 1
fi

echo "[3/7] Running Alembic migrations..."
"$PYTHON_BIN" -m alembic -c db/alembic.ini upgrade head

echo "[4/7] Loading boundaries (36 states, 735 districts) & seeding vehicle classes..."
"$PYTHON_BIN" -m pipeline.run --load-boundaries
if [[ -f "data_lake/reference/district_alias_approved.csv" ]]; then
  "$PYTHON_BIN" -m pipeline.run --import-approved-aliases
fi
"$PYTHON_BIN" -m db.seeds.seed_vehicle_class_map

echo "[5/7] Running idempotent URJA-X full pipeline (chargers, ev, traffic, derived, DQ report)..."
"$PYTHON_BIN" -m pipeline.run all

echo "[6/7] Seeding demo users/proposals & draining job queue..."
"$PYTHON_BIN" -m db.seeds.seed_demo_users
"$PYTHON_BIN" -m pipeline.worker --once

echo ""
echo "URJA-X Demo DB Ready:"
echo "  API Swagger UI : http://localhost:8000/docs"
echo "  DQ Dashboard   : http://localhost:8000/data/quality/dashboard?format=html"
echo "  Demo logins    : admin@urjax.gov.in | mhi.officer@urjax.gov.in | nodal.mh@urjax.gov.in | nodal.ka@urjax.gov.in"

if [[ "$NO_SERVER" -eq 0 && "${SKIP_API:-0}" -ne 1 ]]; then
  echo "[7/7] Starting FastAPI server on http://0.0.0.0:8000 ..."
  exec "$PYTHON_BIN" -m uvicorn api.app:app --host 0.0.0.0 --port 8000
else
  echo "[7/7] --no-server / SKIP_API=1 specified; skipping uvicorn startup."
fi
