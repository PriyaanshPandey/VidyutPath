# URJA-X / VidyutPath — National EV Infrastructure Planning Platform

Open-source, PostgreSQL 16 + PostGIS backed data pipeline, geospatial optimizer, and FastAPI service for state-wise EV charging infrastructure planning, MHI budget allocation, automated site shortlisting, DPR generation, and live asset tracking across all 36 States/UTs of India.

---

## Architecture

```mermaid
flowchart LR
  subgraph Sources["Local Data & Manual Drop Inbox"]
    CSV["Chargers CSV / VAHAN CSVs / IHMCL Traffic"]
    SAT["OSM POIs, Grid Points, Rasters & geoBoundaries (data_lake/)"]
  end

  subgraph Pipeline["Idempotent Python Pipeline (pipeline/)"]
    EX["Extract -> raw.* (immutable text + sha256 batch)"]
    TR["Transform & Dedupe (<=50m PostGIS + rapidfuzz)"]
    VA["Validate -> staging.quarantine (bad rows isolated)"]
    LD["Load -> core.* & Materialized Views"]
    WK["Worker (app.jobs SKIP LOCKED): shortlist_sites, generate_dpr, recompute_state"]
  end

  subgraph DB["PostgreSQL 16 + PostGIS 3.4 (Docker)"]
    LAYERS["Schemas: raw -> staging -> core -> app (with RLS)"]
    DPR["data_lake/dprs/ (PDF DPRs) & backups/"]
  end

  subgraph App["FastAPI + React/MapLibre"]
    API["api/app.py (/auth, /proposals, /mhi, /sites, /stations, /data/quality, /v1/*)"]
    WEB["web/ Dashboard (MapLibre + Optimizer + Data Audit Tab)"]
  end

  CSV --> EX --> TR --> VA --> LD --> LAYERS
  SAT --> LD
  LAYERS <--> WK --> DPR
  LAYERS <--> API --> WEB
```

---

## One-Command Clean-Machine Demo

Prerequisites:
- **Docker Desktop** (running Docker Engine / WSL2 on Windows)
- **Python 3.11+** (Conda environment `evplan` or virtualenv with dependencies from `pyproject.toml`)
- **Node.js 18+** (optional, only if launching the React UI in `web/`)

Run everything from a clean clone (copies `.env.example` -> `.env`, starts PostGIS, migrates Alembic `0001`–`0014`, loads boundaries, runs the full idempotent pipeline, seeds demo users/proposals, drains jobs, and starts FastAPI on port `8000`):

- **Windows (PowerShell):**
  ```powershell
  .\scripts\demo.ps1
  ```
- **Linux / macOS / WSL / Git Bash:**
  ```bash
  make demo
  # or: bash scripts/demo.sh
  ```

Once running:
- **API Swagger UI:** http://localhost:8000/docs
- **Data Quality Dashboard (HTML):** http://localhost:8000/data/quality/dashboard?format=html
- **Data Quality Dashboard (JSON):** http://localhost:8000/data/quality/dashboard
- **Optional React UI:**
  ```bash
  cd web && npm install && npm run dev
  # Opens on http://127.0.0.1:5173
  ```

---

## Repository Layout

| Directory / File | Purpose |
|---|---|
| `api/` | Production FastAPI app (`api.app:app`), JWT + bcrypt auth, RBAC + Postgres RLS dependencies, service layer, audit logging, `/v1/*` DB-backed endpoints |
| `db/` | SQLAlchemy connection helper (`db/connection.py`), Alembic migrations (`0001`–`0014`), idempotent seeds (`seed_vehicle_class_map.py`, `seed_demo_users.py`) |
| `pipeline/` | CLI (`python -m pipeline.run`), `sources.yaml` registry, extract/transform/dedupe/validate/load stages, candidate raster enrichment, DQ reporting, `worker.py`, `dpr.py`, `scheduler.py` |
| `evplan/` | Core mathematical optimization & geospatial placement modules (called by `api/planner_engine.py` directly from DB data) |
| `web/` | React + TypeScript + Vite + MapLibre frontend |
| `data_lake/` | Committed reference boundaries (`reference/`) plus gitignored `inbox/`, `dprs/`, `backups/` |
| `scripts/` | Cross-platform helper scripts (`demo.ps1`, `demo.sh`, `db.ps1`, `db.sh`, `backup_db.ps1`, `backup_db.sh`) |
| `tests/` | Unit, math, budget, spatial, E2E API, fixture pipeline, RLS security, and workflow tests |
| `docs/` | Detailed architecture (`SCHEMA.md`), attribution (`DATA_SOURCES.md`), limitations (`ASSUMPTIONS_AND_LIMITS.md`), reconciliation (`ev_reconciliation.md`), demo script (`DEMO_SCRIPT.md`), open questions (`OPEN_QUESTIONS.md`) |

---

## Common Commands

```bash
# Start/stop local PostGIS container
docker compose up -d postgis
docker compose down

# Run Alembic migrations
alembic -c db/alembic.ini upgrade head

# Run full data pipeline (chargers, VAHAN EV, traffic, derived layers, MVs, DQ report)
python -m pipeline.run all

# Process queued background jobs (shortlist_sites, generate_dpr, recompute_state)
python -m pipeline.worker --once

# Run tests with coverage
pytest -q tests/db tests/unit tests/math tests/budget --cov=api --cov=pipeline --cov=db --cov-report=term-missing

# Rolling pg_dump backup (keeps 7 newest dumps in data_lake/backups/)
./scripts/backup_db.ps1    # Windows
bash scripts/backup_db.sh  # Linux/macOS
```

---

## Documentation Index

- [`docs/SCHEMA.md`](docs/SCHEMA.md) — PostgreSQL `raw`, `staging`, `core`, `app` table & index specification + Mermaid ER diagram
- [`docs/DATA_SOURCES.md`](docs/DATA_SOURCES.md) — Licenses, OpenStreetMap ODbL v1.0 attribution, update cadence, robots/ToS policies
- [`docs/ASSUMPTIONS_AND_LIMITS.md`](docs/ASSUMPTIONS_AND_LIMITS.md) — Unverified class codes, unmapped RTOs, reconciliation gaps, stale data rules
- [`docs/OPEN_QUESTIONS.md`](docs/OPEN_QUESTIONS.md) — Items marked `unverified` pending stakeholder review
- [`docs/API_FLOW.md`](docs/API_FLOW.md) — End-to-end JSON API contracts for State / MHI / Worker / Completion loop
- [`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md) — 3-minute live demo walkthrough
- [`context.md`](context.md) / [`process.md`](process.md) — Live engineering state and phase-by-phase build log
