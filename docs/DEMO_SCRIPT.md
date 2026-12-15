# URJA-X 3-Minute Live Demo Walkthrough

This walkthrough demonstrates the end-to-end URJA-X platform loop in ~3 minutes against a live PostgreSQL 16 + PostGIS database (`api.app:app`).

---

## Pre-Flight (Before Stepping on Stage)

1. Run the one-command demo bootstrap:
   - **Windows PowerShell:** `.\scripts\demo.ps1`
   - **Linux / macOS / Git Bash:** `make demo`
2. Open two browser tabs:
   - **Swagger / API Docs:** `http://localhost:8000/docs`
   - **Data Quality Dashboard (HTML):** `http://localhost:8000/data/quality/dashboard?format=html`
   *(Optional React UI: run `cd web && npm run dev` and open `http://127.0.0.1:5173`)*
3. Set terminal helper tokens or log in via Swagger `/auth/login` using the demo accounts seeded from `.env`:
   - State (Maharashtra): `nodal.mh@urjax.gov.in`
   - Central Ministry (MHI): `mhi.officer@urjax.gov.in`

---

## Minute 0:00 – 0:45 | Live Data Pipeline, Quality Dashboard & Geospatial Layer

1. **Show Data Quality Dashboard (`GET /data/quality/dashboard?format=html` or UI *Audit* tab):**
   - Point out live PostGIS counts (`36` states, `735` districts, `26,529` active stations, `28,485` charger units, `1,372` VAHAN RTOs, `7,278` candidate sites, `6,036` grid assets, `879` toll plazas).
   - Highlight transparent governance: `staging.quarantine` (`2,606` bad rows isolated with reason codes, never silently dropped), deterministic `station_id` dedupe merges, source freshness timestamps, and VAHAN EV reconciliation gaps (`0` states >5%, `126` unmapped RTOs tracked cleanly).
2. *(Optional live terminal flex)* Run an idempotent refresh check:
   ```bash
   python -m pipeline.run all
   ```
   Show unchanged file hashes skip cleanly in seconds without creating duplicate stations or overwriting nodal completions.

---

## Minute 0:45 – 1:30 | Step 1: State Nodal Officer Generates & Submits Proposal

1. Authenticate as `nodal.mh@urjax.gov.in` (`POST /auth/login`).
2. **Generate data-backed State Proposal (`POST /proposals`):**
   - Body: `{"fiscal_year": "2026-27", "requested_amount_inr": 500000000}` (`₹50 Cr`).
   - Show the response payload built dynamically from PostgreSQL/PostGIS (`gap_analysis`, prioritized districts computed by `evplan` directly from `core.*` tables — zero flat files!).
3. **Submit Proposal (`POST /proposals/{proposal_id}/submit`):**
   - Transitions proposal status from `draft` -> `submitted` and logs the action in `app.audit_log`.
   - Briefly show RLS security: State KA (`nodal.ka@urjax.gov.in`) receives `403/404` if trying to read MH's proposal.

---

## Minute 1:30 – 2:15 | Step 2: MHI Reviews National Queue & Allocates Budget Pool

1. Authenticate as `mhi.officer@urjax.gov.in` (`POST /auth/login`).
2. **Review All Submitted State Proposals (`GET /mhi/proposals`):**
   - Compare state demand, EV density, and charger deficit across states.
3. **Create Central Budget Pool (`POST /mhi/budget-pool`):**
   - E.g. `{"fiscal_year": "2026-27", "total_amount_inr": 2000000000}` (`₹200 Cr`).
4. **Approve State Allocation (`POST /mhi/allocations`):**
   - In **one atomic DB transaction**, URJA-X records the allocation, marks the proposal `accepted`, and enqueues `shortlist_sites` in `app.jobs`.
5. Run the worker (`python -m pipeline.worker --once`) — or have the background worker running:
   - `shortlist_sites` places optimal coordinates from `core.candidate_sites` into `app.sites` (`shortlisted`), with reasoning scores & estimated INR costs.
   - `generate_dpr` automatically writes tender-ready PDF DPRs to `data_lake/dprs/` and registers them in `app.dprs` strictly from DB numbers.

---

## Minute 2:15 – 3:00 | Step 3: Site Completion & Live Map / Capacity Update

1. Switch back to `nodal.mh@urjax.gov.in`:
   - `GET /state/allocation` & `GET /sites` show Maharashtra's approved budget, shortlisted GPS sites, and DPR paths.
2. Walk one shortlisted site through the enforced lifecycle via `PATCH /sites/{site_id}/status`:
   - `shortlisted` -> `approved` -> `under_construction` -> **`completed`** (skipping steps is rejected cleanly with `400`).
3. On **`completed`**:
   - In one transaction, URJA-X inserts a new station into `core.stations` (`source='nodal_officer'`, `status='completed_new'`) with deterministic hash `station_id` + planned `core.charger_units`, links `app.sites.station_id`, logs `app.audit_log`, and enqueues `recompute_state`.
4. Run worker once (if polling isn't running) and query:
   - `GET /stations?state=Maharashtra` & `GET /ev/summary?state=Maharashtra` (or refresh UI Map + Analytics).
   - Point out the **newly completed station live on the map** and the updated district charger capacity metrics in `core.mv_station_capacity_by_district` and `core.mv_ev_per_charger_by_district`.
