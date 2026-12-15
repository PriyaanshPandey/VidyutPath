# URJA-X Data Pipeline — Complete Non-Technical & Developer Guide

Welcome to the complete guide to how the **URJA-X / VidyutPath EV Infrastructure Planning Pipeline** works from end to end. Whether you are a government officer, a project reviewer, or a developer joining the team, this document explains **what tools power the system**, **how data travels step by step**, and **what every single created file does**.

---

## 1. What Does This Pipeline Actually Do? (In Plain English)

Imagine building a nationwide EV charging plan across India using spreadsheets from many different government websites and map portals:
- One spreadsheet lists EV chargers across India, but has typos in state/district names, swapped GPS coordinates, and duplicate entries for the same charging station.
- Another set of spreadsheets (from **VAHAN**) shows how many electric 2-wheelers, 3-wheelers, cars, and buses exist in each RTO and state.
- Another dataset (**IHMCL / NHAI**) tracks highway toll plaza traffic, while **map files & satellite layers** show electricity substations, population density, and nighttime economic activity.

Before this pipeline, the app loaded raw files directly from disk every time it started. Now, URJA-X runs an automated **"data factory" inside a spatial database**:
1. **Saves an untouched copy** of every uploaded file so nothing is ever lost.
2. **Cleans, fixes typos, and merges duplicates** (if two rows describe the same charger within 50 metres by the same operator, they become one verified station).
3. **Quarantines bad rows with exact reasons** (instead of silently deleting mistakes like `(0, 0)` ocean coordinates or coordinates that fall outside India).
4. **Powers a secure government workflow**: State Officers generate data-backed budget proposals -> the Ministry (MHI) reviews all states and allocates funds -> an automatic background worker picks exact GPS sites and builds **tender-ready PDF reports (DPRs)** -> when chargers are built, officers mark them complete and the national map updates live.

---

## 2. How Data Flows (Visual Diagrams)

### A. The 4-Layer Data Cleaning Factory (`raw` -> `staging` -> `core` -> `app`)

```mermaid
flowchart TD
    S["Input Files (CSV, GeoJSON, Parquet, GeoTIFF rasters)"] --> E["1. EXTRACT (Save exact original text + SHA-256 fingerprint)"]
    E -->|"File seen before? Skip! (Idempotent)"| SKIP["No duplicate loads"]
    E -->|"New or updated file"| RAW["Layer 1: raw.* (Untouched original rows)"]

    RAW --> T["2. TRANSFORM & MATCH (Fix spelling variants, swap inverted GPS, parse kW text)"]
    T --> D["3. DEDUPE (Merge duplicate chargers within 50 m + H3 spatial grid)"]
    D --> V["4. VALIDATE (Check rules: inside India, valid kW, positive connectors)"]

    V -->|"Failed checks"| Q["staging.quarantine (Isolated with exact reason codes)"]
    V -->|"Passed checks"| CORE["Layer 3: core.* (Verified stations, RTOs, grid, tolls, forecasts)"]

    CORE --> MV["5. REFRESH VIEWS & QUALITY REPORT (Summary tables + Audit JSON/HTML)"]
    CORE <--> APP["Layer 4: app.* (Users, Proposals, Allocations, Sites, DPRs, Jobs, Audit Log)"]
```

### B. The Live Government Planning Loop (State -> MHI -> Worker -> Map)

```mermaid
flowchart LR
    ST["1. State Nodal Officer Logs In (JWT)"] -->|"Generates data-backed plan"| PROP["2. Proposal Created in app.proposals"]
    PROP -->|"Submits to Ministry"| MHI["3. MHI Reviews All States (Budget Pool -> State Allocation)"]
    MHI -->|"Atomic DB Transaction"| JOB["4. Enqueues shortlist_sites Job in app.jobs"]

    JOB -->|"Background Worker picks job"| PLACE["5. Picks Best GPS Sites from core.candidate_sites"]
    PLACE --> DPR["6. Generates PDF DPRs into data_lake/dprs/"]

    DPR --> SITE["7. State Officer Marks Site 'completed'"]
    SITE -->|"In one transaction"| LIVE["8. Inserts New Station into core.stations & Refreshes Capacity Maps"]
```

---

## 3. Tech Stack Explained Simply

| Category | Tool / Library | Plain-English Role |
|---|---|---|
| **Packaging & Containers** | **Docker** & **Docker Compose** | Packages the PostgreSQL/PostGIS database and Python scheduler into identical mini-computers so the whole system starts with one command on Windows, macOS, or Linux. |
| **Database & Maps Engine** | **PostgreSQL 16 + PostGIS 3.4 + pg_trgm** | The central filing cabinet. **PostGIS** lets it understand GPS coordinates, distances in metres, and state/district shapes; **pg_trgm** lets it search misspelled station names rapidly. |
| **Schema Version Control** | **Alembic** + **SQLAlchemy** + **psycopg v3** | **Alembic** works like "undo/redo history" for database tables (`0001` through `0014`), so we never hand-edit the database. **SQLAlchemy** and **psycopg** let Python talk safely to PostgreSQL. |
| **Data Processing** | **Python 3.11/3.12**, **Pandas**, **PyArrow**, **DuckDB** | Reads CSV and Parquet tables cleanly and prepares numeric datasets at high speed. |
| **Geospatial & Rasters** | **GeoPandas**, **Shapely**, **PyProj**, **Pyogrio**, **H3**, **Rasterio**, **OSMnx** | Checks whether GPS pins fall inside real Indian states/districts, groups nearby points into hexagonal map tiles (`H3`), and samples satellite population (**WorldPop**) & nightlight (**VIIRS**) GeoTIFF images directly from disk. |
| **Fuzzy Name Matching** | **RapidFuzz** | Matches differently spelled districts/operators (e.g., *Bengaluru Urban* vs *Bangalore Urban* or *Orissa* vs *Odisha*) using similarity scores, flagging uncertain matches (`< 95%`) for human review. |
| **Data Gatekeeping** | **Pandera** | Acts as a strict security guard that checks every column (valid latitude/longitude, `0 < kW <= 1000`, connector counts > 0) before data enters `core.*`. |
| **Math Optimization & Forecasts** | **SciPy**, **HiGHS (`highspy`)**, **PuLP**, **OR-Tools**, **CVXPY**, **Statsmodels**, **Scikit-learn** | Powers `evplan` to pick the best charging sites within a state's budget (`₹`) and build 2026–2035 EV growth forecasts. |
| **Backend Web Server (API)** | **FastAPI**, **Uvicorn**, **Pydantic** | Exposes clean web URLs (`/auth/login`, `/stations`, `/proposals`, `/mhi/allocations`, `/sites`, `/data/quality/dashboard`) with interactive `/docs` Swagger documentation. |
| **Security & Isolation** | **bcrypt**, **PyJWT**, **PostgreSQL Row-Level Security (RLS)** | Scrambles passwords safely (`bcrypt`), issues temporary login passes (`JWT`), and enforces a database-level lock (`RLS`) so State A can never view or edit State B's draft proposals—even via raw SQL. |
| **PDFs, Schedules & Backups** | **ReportLab**, **APScheduler**, **GitHub Actions**, **`pg_dump`**, **Structlog** | **ReportLab** creates formatted PDF project reports (DPRs); **APScheduler** runs weekly/monthly data refreshes automatically; **`pg_dump`** keeps 7 rolling database backups. |
| **Frontend Dashboard** | **React 18**, **TypeScript**, **Vite**, **MapLibre GL**, **Lucide Icons** | Interactive India map, MHI/State workflow drawer, and live Data Quality Audit dashboard in `web/`. |
| **Automated Testing & Hygiene** | **Pytest**, **pytest-cov**, **HTTPX**, **Ruff**, **MyPy** | Runs 136+ automated tests, measures test coverage, enforces clean code style (`Ruff`), and catches type bugs early (`MyPy`). |

---

## 4. What Was Built in Each Phase (0 to 9)

- **Phase 0 (Setup & Docker):** Folder layout, local PostgreSQL + PostGIS Docker setup, `.env` secrets management, and smoke test.
- **Phase 1 (Database Blueprint):** Created the 4 database layers (`raw`, `staging`, `core`, `app`) via Alembic migrations `0001`–`0005` + initial vehicle class lookup seed.
- **Phase 2 (India Map Boundaries & Name Cleaner):** Loaded 36 Indian States/UTs and 735 Districts, built name normalization + fuzzy matching + ocean/bad-point checks.
- **Phase 3 (EV Charger Pipeline):** Profiled the messy charger CSV, normalized operators/kW ratings, merged duplicate stations within 50 m (`ST_<hash>` IDs), and quarantined invalid rows.
- **Phase 4 (EV Population — VAHAN):** Loaded all 4 VAHAN CSVs (`rto_yearly`, `rto_master`, `state_class`, `rto_district_map`) and built automatic reconciliation audit checks across all 36 states.
- **Phase 5 (Derived Analytics Layers):** Moved candidate sites, grid substations/transformers, 12-month IHMCL toll traffic, and EV forecasts into PostGIS, built fast materialized summary views, and added disk raster enrichment.
- **Phase 6 (Automation, Safety & Backups):** Added one-command `pipeline.run`, source registry (`sources.yaml`), database lock protection (no overlapping runs), inactive-station detection (`>=3` misses -> potentially inactive, `>=6` -> inactive, never deleting rows), scheduler, and rolling `pg_dump` backups.
- **Phase 7 (Secure Backend API + RLS):** Replaced flat-file endpoints with live PostGIS queries, added JWT login + State/MHI/Admin roles + PostgreSQL Row-Level Security + audit logging.
- **Phase 8 (End-to-End Loop & PDF DPRs):** Connected State proposal generation -> MHI budget allocation -> background `worker.py` site shortlisting & PDF DPR creation -> State site completion updating `core.stations` & capacity views automatically.
- **Phase 9 (Hardening & Demo Prep):** Built the HTML/JSON/UI Data Quality Dashboard, added spatial/query performance indexes (`0014`), created tiny fixture tests, tested backup/restore on a fresh container, and added one-command demo scripts (`demo.ps1` / `make demo`).

---

## 5. Complete Directory & File Reference (Every File Created & Its Role)

> Note: Existing core simulation modules (`evplan/`, `forecast_engine/`, `config/`), large raw datasets, and the core UI shell were preserved and connected into the new database pipeline. Below is every file created or tailored as part of building the database & pipeline platform.

### Root Configuration & Memory Files

| File | Role |
|---|---|
| `docker-compose.yml` | Defines the 3 local containers: `postgis` (database), `pipeline` (manual ETL runner), and `scheduler` (automatic background refresh). |
| `Dockerfile.pipeline` | Recipe for building the lightweight Python 3.11 Docker image used by `pipeline` and `scheduler`. |
| `.dockerignore` | Tells Docker to skip multi-GB raw data folders and `node_modules` when building images. |
| `.env.example` | Safe template listing required settings (DB user/db, JWT secret, demo login passwords) without exposing real secrets. |
| `.gitignore` | Prevents secrets (`.env`), database dumps, generated PDFs, and raw heavy files from being committed to Git. |
| `.gitattributes` | Tracks large `.geojson` boundary files in `data_lake/reference/` via Git LFS rules. |
| `pyproject.toml` | Python project definition listing all pipeline, database, optimizer, API, and test dependencies plus `ruff`/`mypy`/`pytest` config. |
| `Makefile` | Shortcut commands for Unix/macOS/Git Bash (`make up`, `make migrate`, `make demo`, `make api`, `make db-test`, `make psql`, `make down`). |
| `README.md` | Main project overview, Mermaid architecture diagram, and clean-machine startup instructions. |
| `context.md` | Living engineering memory: records current tables, row counts, scripts, env vars, and architectural decisions after every phase. |
| `process.md` | Chronological build journal documenting what each phase built, verified checks, and pending manual steps. |
| `PIPELINE_GUIDE.md` | This beginner-friendly guide summarizing the entire architecture, tech stack, flowcharts, and file map. |

---

### Database Layer (`db/`)

| File | Role |
|---|---|
| `db/__init__.py` | Marks `db/` as an importable Python package. |
| `db/connection.py` | Reads `DATABASE_URL` from `.env`/environment and creates reusable SQLAlchemy database connections + PostGIS health ping. |
| `db/alembic.ini` | Configuration telling Alembic where migrations live (`db/migrations/`). |
| `db/migrations/env.py` | Runtime bootstrap that connects Alembic migrations to `get_database_url()`. |
| `db/migrations/README` & `script.py.mako` | Standard Alembic migration README and template file for generating migration scripts. |
| `0001_init_extensions_and_schemas.py` | Enables `postgis` and `pg_trgm` extensions; creates `raw`, `staging`, `core`, `app` schemas. |
| `0002_raw_layer.py` | Creates `raw.ingest_batches` (duplicate-file blocker) and raw TEXT tables for chargers, VAHAN, traffic, grid, and forecasts. |
| `0003_staging_layer.py` | Creates `staging.quarantine` (for rejected rows with reason codes) and cleaned staging tables. |
| `0004_core_layer.py` | Creates main `core.*` tables (`states`, `districts`, `stations`, `charger_units`, `rto`, `ev_registrations_*`, `candidate_sites`, `grid_assets`, `toll_plazas`, `forecast_state`, `data_quality_runs`) with spatial GIST, btree, and trigram indexes. |
| `0005_app_layer.py` | Creates `app.*` workflow tables (`users`, `proposals`, `budget_pools`, `allocations`, `sites`, `dprs`, `jobs`, `audit_log`). |
| `0006_name_aliases_state_scope.py` | Scopes `core.name_aliases` by `state_id` so identically named districts in different states never collide. |
| `0007_phase3_charger_pipeline.py` | Adds `staging.stations_clean`, `staging.dedupe_audit`, and `core.pipeline_runs` tracking columns. |
| `0008_phase4_vahan_updates.py` | Adds unique RTO keys, `is_partial` flag for current-year 2026 VAHAN data, and `core.v_ev_by_district` view. |
| `0009_traffic_scope_and_metadata.py` | Adds `FULL_TRAFFIC` vs `ANNUAL_PASS` scope metadata on IHMCL highway toll traffic tables. |
| `0010_phase5_derived_layers.py` | Adds monthly forecast/history tables plus planner materialized views (`mv_station_capacity_by_district`, `mv_ev_per_charger_by_district`) and refresh SQL function. |
| `0011_phase6_orchestration.py` | Adds `--dry-run`, `--since`, JSON `counts`, and error/report paths to `pipeline_runs` and `data_quality_runs`. |
| `0012_phase7_rls_and_auth.py` | Adds user profile fields, `urjax_app` DB role, and PostgreSQL Row-Level Security (RLS) policies on proposals, allocations, and sites. |
| `0013_phase8_workflow_and_dprs.py` | Adds site cost/config/score columns, unique DPR site linking, and `core.state_benefit_curves`. |
| `0014_phase9_performance_indexes.py` | Adds pre-simplified `geom_map` columns + GIST indexes for fast maps plus functional/composite indexes so API queries run under 50 ms. |
| `db/seeds/seed_vehicle_class_map.py` | Loads all 19 VAHAN vehicle class codes (`2WN`, `3WT`, `HPV`, `OTH`, etc.) marked `verified=false` until domain confirmation. |
| `db/seeds/seed_demo_users.py` | Safely seeds 4 demo accounts (`admin`, `mhi`, `nodal.mh`, `nodal.ka`) + 2 demo proposals using `.env` passwords. |

---

### Data Pipeline & Background Worker (`pipeline/`)

| File | Role |
|---|---|
| `pipeline/__init__.py` (+ subpackage `__init__.py` files) | Package markers for `pipeline`, `extract`, `transform`, `dedupe`, `validate`, `load`, `quality`, and `refresh`. |
| `pipeline/run.py` | Main CLI controller (`python -m pipeline.run all \| chargers \| ev \| traffic \| derived \| refresh-mvs \| dq-report \| --load-boundaries`). |
| `pipeline/sources.yaml` | Central catalog of all 8 data sources (types, inbox folders, fallback paths, weekly/monthly schedules, licenses, ToS notes). |
| `pipeline/sources.py` | Reads `sources.yaml` and automatically picks up new files dropped into `data_lake/inbox/` (or falls back to local files). |
| `pipeline/locks.py` | Uses PostgreSQL advisory locks so two pipeline runs can never overlap, and cleans up interrupted runs after a crash. |
| `pipeline/scheduler.py` | Built-in cron scheduler (`APScheduler`) triggering weekly/monthly pipelines automatically inside Docker Compose. |
| `pipeline/backup.py` | Python helper that calls `pg_dump` into `data_lake/backups/` and retains the newest 7 rolling backups. |
| `pipeline/extract/profile_chargers.py` | Inspects messy raw charger data before cleaning and generates `docs/charger_profile.md`. |
| `pipeline/extract/chargers.py` | Loads raw charger CSV rows as text into `raw.chargers_csv` using SHA-256 hashing so identical files are skipped. |
| `pipeline/extract/vahan.py` | Loads all 4 VAHAN EV registration CSVs (`F1`–`F4`) idempotently into `raw.vahan_*` tables. |
| `pipeline/extract/traffic.py` | Loads 12 monthly IHMCL toll traffic CSV files into `raw.ihmcl_traffic`. |
| `pipeline/transform/name_normaliser.py` | Cleans state/district names (lowercasing, `&` -> `and`, trimming noise words like `district`, handling historical variants). |
| `pipeline/transform/admin_resolver.py` | Resolves state & district IDs with confidence scores using exact aliases, fuzzy `rapidfuzz` matching, and GPS point-in-polygon fallback. |
| `pipeline/transform/chargers.py` | Cleans charger rows, fixes unambiguously swapped lat/lon, canonicalises CPO operator names, and parses free-text kW/connector ratings. |
| `pipeline/transform/vahan.py` | Unpivots wide year (`y2014..y2026`) and hyphenated vehicle-class columns (`2-3N`) cleanly into normalized staging rows. |
| `pipeline/transform/traffic.py` | Standardizes monthly IHMCL toll traffic records, isolating missing/bad coordinates before core loading. |
| `pipeline/dedupe/chargers.py` | Clusters duplicate stations within 50 m (`H3` + `rapidfuzz` + PostGIS distance), logs merges to `staging.dedupe_audit`, and computes deterministic `ST_<hash>` IDs. |
| `pipeline/validate/chargers.py` | Runs Pandera + domain validation rules (India bounds, polygon-state mismatch, valid kW, positive connectors) routing failures to `staging.quarantine`. |
| `pipeline/load/boundaries.py` | Loads simplified valid geoBoundaries shapes into `core.states`/`core.districts` and generates `district_alias_review.csv` for `<95` fuzzy matches. |
| `pipeline/load/chargers.py` | Upserts verified stations/units, manages station links, merges external refreshes into `nodal_officer` completions (`<=50m`), and flags unseen stations (`>=3` misses `potentially_inactive`, `>=6` `inactive`). |
| `pipeline/load/vahan.py` | Loads `core.rto`, yearly/category/class EV tables, and runs full arithmetic & state-vs-RTO reconciliation checks (`docs/ev_reconciliation.md`). |
| `pipeline/load/traffic.py` | Upserts canonical toll plazas and appends monthly PCU traffic idempotently by `(plaza_id, month)`. |
| `pipeline/load/derived.py` | Loads `core.candidate_sites`, `core.grid_assets`, and state EV forecasts from prepared Parquet/CSV artifacts. |
| `pipeline/enrich_candidates.py` | Recomputes nearest substation distance, nearest toll traffic, and disk raster values (**WorldPop** + **VIIRS**) for any newly added candidate site. |
| `pipeline/refresh/mvs.py` | Safely refreshes planner materialized views after loads or site completions. |
| `pipeline/quality/report.py` | Compiles table counts, quarantine breakdowns, dedupe totals, station status, source freshness, and VAHAN gaps into `core.data_quality_runs` & `data/quality/latest_data_quality_report.json`. |
| `pipeline/worker.py` | Background job processor (`FOR UPDATE SKIP LOCKED` on `app.jobs`) running `shortlist_sites`, `generate_dpr`, and `recompute_state`. |
| `pipeline/dpr.py` | Uses `ReportLab` to build tender-ready PDF Detailed Project Reports in `data_lake/dprs/` strictly from database figures. |

---

### FastAPI Backend Layer (`api/`)

| File | Role |
|---|---|
| `api/__init__.py` & `api/README.md` | Package marker and quick API usage documentation. |
| `api/app.py` | Main unified FastAPI application mounting all new workflow/auth routes alongside DB-backed `/v1/*` map/forecast endpoints and `/docs`. |
| `api/auth.py` | Handles `bcrypt` password verification and `PyJWT` access/refresh token creation & validation. |
| `api/db.py` | Provides database sessions wrapped with PostgreSQL RLS role/state context (`urjax_app`) and audit-log helper `write_audit_log()`. |
| `api/deps.py` | FastAPI security dependencies checking user roles (`state`, `mhi`, `admin`) on protected endpoints. |
| `api/schemas.py` | Strictly typed Pydantic v2 request/response models used for automatic validation and `/docs` Swagger schemas. |
| `api/routers.py` | Defines HTTP routes: `/auth/*`, `/admin/users`, `/stations*`, `/ev/summary`, `/proposals*`, `/mhi/*`, `/state/allocation`, `/sites*`, `/data/quality*`. |
| `api/services.py` | Business logic behind proposals, MHI budget pools/allocations, site lifecycle validation (`shortlisted -> approved -> under_construction -> completed`), station auto-registration, and HTML/JSON quality dashboard. |
| `api/planner_engine.py` | Bridges the database (`core.*`) directly into the `evplan` optimizer to generate state proposals, shortlist sites inside an allocated budget, and recompute benefit curves. |
| `api/v1_db.py` | Replaces legacy flat-file reads in `/v1/*` map, accessibility, traffic, forecast, and quality endpoints with fast PostgreSQL/PostGIS SQL queries. |

---

### Scripts, Reference Data, Frontend Integration, CI & Tests

| Folder / File | Role |
|---|---|
| `scripts/demo.ps1` & `scripts/demo.sh` | **One-command demo** scripts (Windows PowerShell & Linux/macOS/Bash): copy `.env`, start PostGIS, migrate DB, load data, seed demo users, drain jobs, and start FastAPI. |
| `scripts/db.ps1` & `scripts/db.sh` | Helper CLI wrappers for `up`, `down`, `psql`, `migrate`, and `test`. |
| `scripts/backup_db.ps1` & `scripts/backup_db.sh` | One-click wrappers triggering rolling `pg_dump` backups via `pipeline/backup.py`. |
| `data_lake/reference/` | Stores full-resolution India states (`36`) & districts (`735`) GeoJSONs, `README.md`, and `district_alias_review.csv` (`148` low-confidence district suggestions awaiting human review). |
| `.github/workflows/refresh.yml` | Optional GitHub Actions cron/manual workflow to run `pipeline.run all` remotely if a DB secret is configured. |
| `web/src/api/workflow.ts` & `web/src/components/WorkflowPanel.tsx` | Frontend TypeScript client and interactive UI panel for login, proposals, MHI allocation, DPR download, and marking sites complete. |
| `tests/fixtures/tiny_chargers.csv` | Small 5-row synthetic dataset testing duplicate merges, swapped GPS detection, different-operator separation, and `(0,0)` quarantine. |
| `tests/db/test_postgis_smoke.py` | Verifies PostGIS version, `pg_trgm`, and the 4 core database schemas. |
| `tests/db/test_schema_phase1.py` | Verifies every required table, GIST spatial index on every geometry/geography column, btree/trigram index, and class seed. |
| `tests/db/test_phase2_boundaries_and_names.py` | Tests 36 states, 735 districts, invalid geometries = 0, fuzzy/alias matching, and ocean points returning `None`. |
| `tests/db/test_phase3_charger_pipeline.py` | Tests unit/kW text parsing, synthetic dedupe (merging same-operator near-dups while separating different operators), quarantine reasons, and delta re-runs. |
| `tests/db/test_phase4_vahan_pipeline.py` & `test_phase_traffic_pipeline.py` | Tests VAHAN unpivoting (including hyphenated classes), reconciliation checks, district view conservation, and monthly toll traffic idempotency. |
| `tests/db/test_phase5_derived_layers.py` | Verifies candidate/grid/forecast DB loads, raster candidate enrichment, and fast materialized views. |
| `tests/db/test_phase6_orchestration.py` | Simulates missing stations (`3x` -> `potentially_inactive`, no deletions), transaction crash rollback, advisory lock conflict exit, and DQ JSON output. |
| `tests/db/test_phase7_api_and_rls.py` | Tests JWT auth, cross-state API blocking (`403/404`), raw SQL Row-Level Security enforcement, MHI read-only isolation, and `/v1/*` compatibility. |
| `tests/db/test_phase8_e2e_workflow.py` | Runs the complete loop end-to-end: State proposal -> MHI pool & allocation -> worker shortlists + PDF DPR -> State marks complete -> new station + live capacity MV update. |
| `tests/db/test_phase9_hardening_and_fixtures.py` | Tests tiny-fixture charger E2E idempotency, Data Quality Dashboard JSON/HTML responses, `<50 ms` `EXPLAIN ANALYZE` queries, and `bbox` map filtering. |

---

### Generated Documentation (`docs/`)

| File | Role |
|---|---|
| `docs/SCHEMA.md` | Technical table dictionary + Mermaid Entity-Relationship diagram for every table and view. |
| `docs/DATA_SOURCES.md` | Source owners, licenses (including **OpenStreetMap ODbL v1.0**), update cadences, and manual-upload/robots rules. |
| `docs/ASSUMPTIONS_AND_LIMITS.md` | Honest disclosure of unverified vehicle classes, unmapped RTOs, reconciliation differences, and placeholder planning parameters. |
| `docs/OPEN_QUESTIONS.md` | Exact registry (`OQ-001`..`OQ-119`) of items intentionally marked `unverified` instead of guessed. |
| `docs/API_FLOW.md` | Exact JSON request/response contract for connecting any frontend to the Phase 8 workflow. |
| `docs/DEMO_SCRIPT.md` | Step-by-step 3-minute live walkthrough guide. |
| `docs/charger_profile.md` & `docs/ev_reconciliation.md` | Auto-generated data audit reports profiling raw charger anomalies and VAHAN EV arithmetic/state-vs-RTO gaps. |

---

## 6. Quick Start & Common Everyday Commands

To start everything from scratch on a new machine:
- **Windows:** `.\scripts\demo.ps1`
- **Linux / macOS:** `make demo`

Once running:
- **Interactive API Explorer:** http://localhost:8000/docs
- **Live Data Quality Dashboard:** http://localhost:8000/data/quality/dashboard?format=html
- **Run a Manual Refresh:** `python -m pipeline.run all`
- **Process Queued Worker Jobs:** `python -m pipeline.worker --once`
- **Take a Rolling Backup:** `.\scripts\backup_db.ps1` (or `bash scripts/backup_db.sh`)
