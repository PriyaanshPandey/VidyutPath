# VidyutPath (Urja-X) — All-India EV Charging Infrastructure & Growth Forecast Platform

**In one sentence:** VidyutPath cleans real Indian vehicle, charger, road, toll, and power-grid datasets into a central spatial database, calculates where charging stations are missing, helps state and central officials plan and fund new stations with downloadable PDF reports, and tracks newly built chargers live on an interactive map across all **36 States & Union Territories** and **735 Districts**.

---

## System Flowchart & Architecture

Every block below uses plain-English names and shows the key technologies powering that part of the system. Click any block in the diagram to jump straight to its code folder.

```mermaid
flowchart TB
    subgraph Sources["1. Real-World Data Sources & Drop Inbox"]
        SrcChargers["Public Charging Stations File — Raw CSV (39,641 rows)"]
        SrcVehicles["Electric Vehicle Registrations (4 Files) & Sales — CSV & Excel"]
        SrcTraffic["Highway Toll Traffic (12 Monthly Files) — FASTag CSVs"]
        SrcGeoGrid["State/District Maps, Power Grid & Candidate Places — GeoJSON, CSV, Parquet"]
        SrcRasters["Population & Night-Lights Maps (Kept on Disk) — WorldPop & VIIRS GeoTIFF"]
    end

    subgraph Pipeline["2. Automated Data Cleaning Factory (Python, Docker, APScheduler)"]
        Extract["Extract & File Fingerprint Check — Python, SHA-256 Hashing, SQLAlchemy"]
        Clean["Clean, Match Spellings, Deduplicate (50 m) & Validate — Pandas, GeoPandas, RapidFuzz, H3, Pandera"]
        Scheduler["Scheduled Refreshes, Locks, Quality Reports & Backups — APScheduler, Advisory Locks, pg_dump"]
    end

    subgraph Storage["3. Central Spatial Database (Docker Compose)"]
        Database["PostgreSQL 16 + PostGIS 3.4 (4 Layers: Raw -> Staging & Quarantine -> Core -> Application) — Alembic Migrations"]
    end

    subgraph Intelligence["4. Optimization, Forecasting & Background Worker"]
        Settings["Settings & Sample Test Data — YAML Configs, Pydantic, Python"]
        DemandGap["Energy Demand, Queue Capacity & Charging Gap Analysis — H3 Hexagons, SciPy, HiGHS Solver"]
        Optimizer["Site Shortlisting & Fair Budget Splitter — HiGHS Solver, Lazy Greedy, CVXPY Optimizer"]
        Forecast["EV Growth Forecast Engine (2014-2035) — Statsmodels ETS, Prophet, Machine Learning"]
        Worker["Background Job Worker & Tender PDF Generator — PostgreSQL Job Queue, ReportLab PDF"]
    end

    subgraph Experience["5. Web APIs, Interactive Frontend & Verification"]
        Backend["FastAPI Backend Server — FastAPI, Uvicorn, Pydantic, bcrypt, Login Tokens, Row Security"]
        Frontend["React + MapLibre Web Dashboard & Forecast Viewer — React 18, TypeScript, Vite, MapLibre GL, Tailwind, Streamlit"]
        Tests["Automated Tests & Research Notebooks — Pytest, Ruff, Mypy, Jupyter (21 Notebooks)"]
    end

    SrcChargers --> Extract
    SrcVehicles --> Extract
    SrcTraffic --> Extract
    SrcGeoGrid --> Clean
    SrcRasters -->|"sampled at candidate coordinates"| Clean

    Extract -->|"untouched original rows"| Clean
    Clean -->|"verified tables, merge logs & quarantine"| Database
    Scheduler -->|"triggers weekly/monthly runs & saves 7 backups"| Extract
    Scheduler -->|"refreshes summary views & quality report"| Database

    Settings -->|"energy, wait-time & cost rules"| DemandGap
    Settings -->|"equipment, grid & land costs"| Optimizer
    Database -->|"verified EVs, stations & boundaries"| DemandGap
    Database -->|"monthly EV sales history"| Forecast
    DemandGap -->|"unserved charging hotspots"| Optimizer
    Forecast -->|"2026-2035 EV growth projections"| Optimizer

    Database <-->|"reads maps & saves proposals, allocations, completions"| Backend
    Optimizer -->|"generates data-backed state proposals"| Backend
    Backend -->|"adds shortlist & report jobs to queue"| Database
    Database -->|"polls queued jobs"| Worker
    Worker -->|"calls site placement optimizer"| Optimizer
    Worker -->|"saves shortlisted GPS sites, PDF reports & refreshed views"| Database

    Backend -->|"JSON, GeoJSON maps & PDF downloads"| Frontend
    Frontend -->|"logins, proposals, budgets & site completions"| Backend
    Forecast -->|"standalone forecast explorer"| Frontend
    Optimizer -->|"accuracy & fairness checks"| Tests

    click SrcChargers "./EV-Charger" "Open raw charger CSV"
    click SrcVehicles "./EV-Population" "Open EV registration files"
    click SrcTraffic "./Trafic data" "Open highway toll traffic files"
    click SrcGeoGrid "./Electricity-Data" "Open grid and map files"
    click Extract "./pipeline/extract" "Open data extraction scripts"
    click Clean "./pipeline/transform" "Open cleaning, deduplication, and validation scripts"
    click Scheduler "./pipeline/scheduler.py" "Open scheduler, locks, and backup scripts"
    click Database "./db" "Open database migrations and connection setup"
    click Settings "./config" "Open YAML configuration files"
    click DemandGap "./evplan/demand" "Open demand and charging gap modules"
    click Optimizer "./evplan/placement" "Open site placement and budget optimization"
    click Forecast "./forecast_engine" "Open 2014-2035 EV growth forecast engine"
    click Worker "./pipeline/worker.py" "Open background job worker and PDF generator"
    click Backend "./api" "Open FastAPI backend server"
    click Frontend "./web/src" "Open React and MapLibre web dashboard"
    click Tests "./tests" "Open automated tests and research notebooks"
```

---

## Data Ingestion Pipeline Sources

Every dataset enters the system through the automated pipeline in [pipeline/](pipeline/), which also watches a manual drop folder ([data_lake/inbox/](data_lake/inbox/)) for updated files:

| Data Source | Where It Lives | What Goes In | How the Pipeline Cleans & Uses It |
|---|---|---|---|
| **Public Charging Stations** | [EV-Charger/](EV-Charger/) | `39,641` raw charger rows (network operator, public/private ownership, state, district, address, latitude/longitude, connector types, kW power rating, connector count). | Fixes swapped coordinates, standardises operator names, merges duplicates within `50 metres` (`26,529` unique stations / `28,485` charger unit specs), and isolates invalid rows into a quarantine table. |
| **Electric Vehicle Registrations (4 Files)** | [EV-Population/vahan/](EV-Population/vahan/) | Yearly counts (`2014–2026`), vehicle-category totals (2-wheeler, 3-wheeler, 4-wheeler, bus, others), state vehicle-class breakdowns (`6.43M` total battery EVs), and `1,372` transport-office-to-district mappings. | Matches inconsistent state/district spellings via normalization and fuzzy text matching (`RapidFuzz`), checks arithmetic consistency, and leaves unmapped offices empty rather than guessing. |
| **Highway Toll Traffic (12 Monthly Files)** | [Trafic data/](Trafic%20data/) | `12` monthly traffic reports across `879` National Highway toll plazas (`8,761` valid monthly records). | Appends monthly traffic safely by toll plaza and month; rows missing coordinates (`2,382`) are placed in quarantine with reason codes. |
| **State & District Map Boundaries** | [data_lake/reference/](data_lake/reference/), [data/boundaries/](data/boundaries/) | Full-resolution polygon boundaries for `36` States/Union Territories and `735` Districts. | Validates every geometry, stores fast simplified map shapes for web rendering, and powers point-in-polygon location lookups. |
| **Power Grid & Candidate Sites** | [Electricity-Data/](Electricity-Data/), [data/snapshots/](data/snapshots/), [EV-Roads/](EV-Roads/) | `1.72M` raw electricity points (filtered to `6,036` substations, transformers, and plants) plus `7,278` candidate commercial locations (fuel pumps, parking, malls) and road networks. | Attaches nearest grid distance, nearest toll traffic, and district IDs to every candidate site. |
| **EV Sales History & 2035 Forecasts** | [forecast_engine/](forecast_engine/) | Historical monthly EV registrations (`2014–2026`) and 2026–2035 projections across Low, Base, and High scenarios. | Loaded into the Core database layer (`1,080` annual + `12,765` monthly forecast rows) to power future-year planning and charts. |
| **Large Satellite Maps (Kept on Disk)** | [EV-Population/data/](EV-Population/data/), [EV-NightLights/data/](EV-NightLights/data/) | WorldPop `1 km` population density map, VIIRS `500 m` night-lights map, and `129 MB` power transmission lines. | **Not loaded into database tables** to keep the database fast; sampled directly from disk (`Rasterio`) whenever candidate sites are enriched. |

---

## How the Central Database Works

The platform runs **PostgreSQL 16 + PostGIS 3.4** inside Docker Compose ([docker-compose.yml](docker-compose.yml)), with all schema changes managed cleanly through **14 Alembic migrations** ([db/migrations/](db/migrations/)). Data is separated into **four clear layers**:

1. **Layer 1 — Raw Tables (Untouched Source Copies)**
   - Stores exact original text columns from every uploaded charger, vehicle registration, toll traffic, electricity, and forecast file alongside a file fingerprint (`SHA-256` hash) and batch ID.
   - If you run the pipeline twice on the exact same file, the fingerprint check skips it automatically so no duplicates are ever created.

2. **Layer 2 — Staging & Quarantine (Cleaning Workspace)**
   - Standardises state and district names, fixes unambiguously swapped coordinates, parses free-text charger kW ratings, and logs every 50-metre duplicate station merge in an audit table.
   - **Never silently deletes bad data:** rows with coordinates in the ocean, outside India, inside the wrong state polygon, or with invalid kW ratings are sent to the **Quarantine table** with clear reason codes (`224` charger rows and `2,382` traffic rows quarantined).

3. **Layer 3 — Core Tables (Verified Map & Analytics Data)**
   - Holds the clean, trusted data read by the FastAPI server and optimization engine: `36` states, `735` districts, name-spelling aliases, `67` operators, `26,529` deduplicated stations (with stable deterministic IDs), `28,485` charger units, `1,372` transport offices, vehicle counts, `7,278` candidate sites, `6,036` grid assets, `879` toll plazas, forecasts, data quality run logs, and two fast **Pre-Computed Summary Views** (station capacity by district and EVs-per-charger by district).
   - Uses spatial (`GIST`) and text-search (`pg_trgm`) indexes so map queries return in **under 50 milliseconds**.

4. **Layer 4 — Application Tables (Government Workflow & Security)**
   - Stores user accounts (`bcrypt` password hashes), state funding proposals, central ministry budget pools and allocations, shortlisted deployment sites, links to generated PDF project reports, the background job queue, and a full audit log.
   - Protected by **Database Row-Level Security**: even at the SQL level, a State Officer can only view and edit proposals and sites belonging to their own state.

*(Note: The repository also includes the earlier standalone [ux_service/](ux_service/) SQLite workflow module and [data/snapshots/](data/snapshots/) Parquet files for lightweight testing without Docker.)*

---

## How Data Flows End-to-End

### A. Automated Data Refresh & Quality Audit
1. **Scheduled or Manual Trigger:** `APScheduler` (in Docker) or `python -m pipeline.run all` acquires a database lock so two runs never overlap.
2. **Extract → Clean → Deduplicate → Validate:** Unseen files move from `Raw` → `Staging` → `Core`, quarantining errors and keeping inactive stations (`>=3` missed refreshes marked potentially inactive; `>=6` marked inactive—never deleted, and officer-built stations are protected).
3. **Refresh & Audit:** Summary views refresh and a fresh JSON + HTML Data Quality Report is saved for the `/data/quality/dashboard` endpoint and the React Data Audit tab.

### B. Live Government Planning Loop (State → Ministry → Worker → Live Map)
1. **State Officer Logs In:** Logs into the web app (`POST /auth/login`), receiving a secure login token scoped to their state.
2. **Proposal Generated & Submitted:** State Officer requests a funding plan (`POST /proposals/generate`). The backend runs the `evplan` optimizer on live Core database tables and saves a `draft` proposal, which the officer submits (`POST /proposals/{id}/submit`).
3. **Ministry Reviews & Allocates Funds:** The Ministry of Heavy Industries reviews all state proposals (`GET /mhi/proposals`), sets a budget pool (`POST /mhi/budget-pool`), and approves a state allocation (`POST /mhi/allocations`). In **one atomic database transaction**, the proposal is marked `accepted`, the allocation is saved, and a `shortlist_sites` job is pushed into the database job queue.
4. **Background Worker Picks Optimal GPS Sites:** [pipeline/worker.py](pipeline/worker.py) claims the queued job, calls the placement engine to select optimal candidate sites and charger mixes within the approved budget, saves them as `shortlisted`, and queues a PDF report job.
5. **Tender PDF Reports Generated:** The worker runs [pipeline/dpr.py](pipeline/dpr.py) (`ReportLab`) to build a downloadable PDF Detailed Project Report per site strictly from database numbers, saved in [data_lake/dprs/](data_lake/dprs/).
6. **Officer Marks Built → Map Auto-Updates:** The State Officer advances each site step-by-step (`shortlisted → approved → under_construction → completed` via `PATCH /sites/{id}/status`). Completing a site atomically registers the new station into the live Core stations table and queues a background recompute job to refresh district capacity maps.

---

## Block-by-Block Technology & Folder Map

| Block | Plain-English Role | Key Technologies | Where to Look |
|---|---|---|---|
| **Data Sources & Drop Inbox** | Stores raw charger, vehicle, traffic, map, grid, and satellite raster datasets. | `CSV`, `Excel`, `GeoJSON`, `GeoTIFF`, `OpenStreetMap` | [EV-Charger/](EV-Charger/), [EV-Population/](EV-Population/), [Trafic data/](Trafic%20data/), [Electricity-Data/](Electricity-Data/), [EV-Roads/](EV-Roads/), [data_lake/](data_lake/) |
| **Data Cleaning Factory** | Extracts raw text, fixes spellings, merges 50 m duplicates, validates rules, schedules runs, and creates backups. | `Python`, `Pandas`, `GeoPandas`, `RapidFuzz`, `H3`, `Pandera`, `APScheduler`, `pg_dump` | [pipeline/](pipeline/) |
| **Central Spatial Database** | 4-layer relational & geospatial store (`Raw`, `Staging`, `Core`, `Application`) with fast spatial indexes and state isolation. | `PostgreSQL 16`, `PostGIS 3.4`, `SQLAlchemy 2`, `Alembic`, `psycopg 3`, `Docker Compose` | [db/](db/), [docker-compose.yml](docker-compose.yml), [docs/SCHEMA.md](docs/SCHEMA.md) |
| **Settings & Sample Generator** | Holds all cost, energy, and policy numbers in YAML files plus synthetic city generators for testing. | `YAML`, `Pydantic`, `Python` | [config/](config/), [evplan/config/](evplan/config/), [evplan/synth/](evplan/synth/) |
| **Demand, Gap & Placement Engine** | Models daily EV charging demand, queueing wait limits, road gaps, site placement, fair budget splitting, and site explanations. | `H3`, `SciPy`, `HiGHS Solver`, `OR-Tools`, `CVXPY`, `Decimal Ledger` | [evplan/](evplan/), [api/planner_engine.py](api/planner_engine.py) |
| **EV Growth Forecast Engine** | Projects monthly and annual EV adoption (`2014–2035`) and future AC/DC charger requirements. | `Statsmodels ETS`, `Prophet`, `Optuna`, `Scikit-Learn`, `Parquet` | [forecast_engine/](forecast_engine/), [evplan/forecast/](evplan/forecast/) |
| **Background Worker & PDF Generator** | Polls the database job queue to shortlist GPS sites, build tender PDF reports, and refresh state capacity views. | `PostgreSQL SKIP LOCKED Queue`, `ReportLab` | [pipeline/worker.py](pipeline/worker.py), [pipeline/dpr.py](pipeline/dpr.py) |
| **FastAPI Backend Server** | Serves REST APIs for maps, forecasts, optimization, officer logins, proposals, allocations, site status, and data quality. | `FastAPI`, `Uvicorn`, `Pydantic`, `bcrypt`, `PyJWT` | [api/](api/), [evplan/api/](evplan/api/), [ux_service/](ux_service/) |
| **Interactive Web Dashboard & Forecast UI** | All-India interactive map, live budget & equity sliders, Ministry/State workflow panels, data audit tab, and forecast viewer. | `React 18`, `TypeScript`, `Vite`, `MapLibre GL`, `Tailwind CSS`, `Streamlit` | [web/src/](web/src/), [forecast_engine/app.py](forecast_engine/app.py) |
| **Tests & Research Notebooks** | Verifies database schemas, pipeline idempotency, state isolation, math invariants, end-to-end workflows, and 21 analysis studies. | `Pytest`, `HTTPX`, `Ruff`, `Mypy`, `Jupyter Notebooks` | [tests/](tests/), [notebooks/](notebooks/), [DECISION_LOG.md](DECISION_LOG.md) |

---

## Quick Start (One-Command Demo & Local Setup)

### Prerequisites
- **Git LFS** (for large map, grid, and snapshot files)
- **Docker Desktop** (running PostgreSQL 16 + PostGIS locally)
- **Python 3.11+** (recommended: Conda environment `evplan`)
- **Node.js 18+** (to run the React web dashboard)

### 1. Clone & Install Dependencies
```powershell
git lfs install
git clone https://github.com/PriyaanshPandey/VidyutPath.git
cd VidyutPath
git lfs pull

conda create -n evplan python=3.12 -y
conda activate evplan
pip install -e ".[dev]"
```

### 2. Start the Database, Pipeline & Backend (One Command)
Copies `.env.example` to `.env`, starts PostGIS in Docker, runs all 14 Alembic migrations, loads boundaries & datasets, seeds demo accounts, drains background jobs, and launches the FastAPI server on port `8000`:

- **Windows (PowerShell):**
  ```powershell
  .\scripts\demo.ps1
  ```
- **Linux / macOS / WSL / Git Bash:**
  ```bash
  make demo
  ```

Once running:
- **Interactive API Docs:** http://localhost:8000/docs
- **Live Data Quality Dashboard:** http://localhost:8000/data/quality/dashboard?format=html

### 3. Launch the Interactive React Dashboard
In a second terminal:
```powershell
cd web
npm install
npm run dev
```
Open **http://localhost:5173/** in your browser (also includes `/audit` and `/workflow` views).

Optional standalone EV Forecast viewer:
```powershell
streamlit run forecast_engine/app.py
```

---

## Everyday Operations & Test Commands

```powershell
# Start / stop database containers
.\scripts\db.ps1 up        # or: docker compose up -d postgis
.\scripts\db.ps1 down      # or: docker compose down

# Run database migrations & full data pipeline
alembic -c db/alembic.ini upgrade head
python -m pipeline.run all

# Process queued site-shortlisting & PDF report jobs
python -m pipeline.worker --once

# Create a rolling database backup (keeps 7 newest dumps in data_lake/backups/)
.\scripts\backup_db.ps1

# Run code checks and automated test suites
ruff check evplan tests api pipeline db
ruff format --check evplan tests api pipeline db
mypy evplan api pipeline db
pytest -q
```

---

## Project Structure & Documentation Index

```text
VidyutPath/
├── api/                  # Database-backed FastAPI server, auth, row security, planner engine & /v1/* routes
├── db/                   # SQLAlchemy connection, 14 Alembic migrations & seed scripts
├── pipeline/             # Data extraction, cleaning, 50 m deduplication, validation, scheduler, worker & PDF reports
├── evplan/               # Core optimization, demand, spatial, gap, budget splitter & forecast integration
├── forecast_engine/      # 2014–2035 EV growth forecasting notebook, Parquet outputs & Streamlit app
├── web/                  # React + TypeScript + Vite + MapLibre GL interactive dashboard
├── ux_service/           # Standalone SQLite workflow service (lightweight local fallback)
├── config/               # YAML configuration files (policy, costs, charger types, scenarios, solver, weights, paths)
├── data_lake/            # Full-resolution boundaries (reference/), manual drop inbox/, generated PDFs (dprs/) & backups/
├── data/                 # Map boundaries, cached Parquet snapshots & data quality JSON reports
├── EV-Charger/           # 39,641 raw public EV charger records
├── EV-Population/        # VAHAN 2014–2026 vehicle registrations + WorldPop 1 km population raster
├── EV-NightLights/       # NOAA/VIIRS 500 m satellite night-lights GeoTIFF
├── EV-Roads/             # OpenStreetMap roads, National Highways & candidate places
├── Electricity-Data/     # 1.72M electricity grid points & transmission lines
├── Trafic data/          # 12 monthly FASTag National Highway toll traffic CSVs
├── scripts/              # Cross-platform demo, database & backup helper scripts (.ps1 & .sh)
├── notebooks/            # 21 reproducible Jupyter research notebooks + companion scripts
├── docs/                 # Detailed architecture, schema, data sources, API flow, demo script & open questions
└── tests/                # Unit, math, budget, spatial, database, row-security & end-to-end workflow tests
```

### Further Reading
- [PIPELINE_GUIDE.md](PIPELINE_GUIDE.md) — Detailed beginner-friendly pipeline & file-by-file reference
- [docs/SCHEMA.md](docs/SCHEMA.md) — Full PostgreSQL table dictionary & entity-relationship diagram
- [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md) — Data licenses, OpenStreetMap ODbL attribution & update rules
- [docs/API_FLOW.md](docs/API_FLOW.md) — JSON request/response contracts for State, Ministry, Worker & Map updates
- [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) — 3-minute live demo walkthrough
- [docs/ASSUMPTIONS_AND_LIMITS.md](docs/ASSUMPTIONS_AND_LIMITS.md) & [docs/OPEN_QUESTIONS.md](docs/OPEN_QUESTIONS.md) — Known data gaps and items pending review
- [context.md](context.md) & [process.md](process.md) — Live system state and phase-by-phase build log
