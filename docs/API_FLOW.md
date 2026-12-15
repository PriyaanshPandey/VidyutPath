# URJA-X End-to-End API Flow & Frontend Contracts

This document specifies the JSON contracts connecting the React dashboard (`web/`) to the Phase 7/8 PostgreSQL + RLS FastAPI service (`api/app.py`).

## 1. Authentication (`POST /auth/login`, `POST /auth/refresh`)

### `POST /auth/login`
**Request:**
```json
{
  "email": "nodal.mh@urjax.gov.in",
  "password": "<env_password>"
}
```
**Response (`200 OK`):**
```json
{
  "access_token": "<jwt_access>",
  "refresh_token": "<jwt_refresh>",
  "token_type": "bearer",
  "user": {
    "user_id": "uuid",
    "email": "nodal.mh@urjax.gov.in",
    "role": "state",
    "state_id": "93758946B23411113809708",
    "full_name": "Maharashtra State Nodal Officer",
    "is_active": true
  }
}
```
Send `Authorization: Bearer <access_token>` on all `/proposals*`, `/mhi/*`, `/state/*`, `/sites*`, and `/admin/*` requests.

---

## 2. State Nodal Officer: Proposal Builder (`POST /proposals/generate`, `POST /proposals/{id}/submit`)

### `POST /proposals/generate` (Role: `state` or `admin`)
Runs the `evplan` optimization & gap engine against live PostgreSQL tables (`core.ev_registrations_by_category`, `core.stations`, `core.candidate_sites`, `core.districts`) and saves a `'draft'` proposal into `app.proposals`.

**Request:**
```json
{
  "fiscal_year": "2026-27",
  "requested_amount": 50000000.0,
  "scenario": "base",
  "alpha": 1.0
}
```
**Response (`201 Created`):**
```json
{
  "proposal_id": "uuid",
  "state_id": "93758946B23411113809708",
  "state_name": "Maharashtra",
  "fiscal_year": "2026-27",
  "requested_amount": 50000000.0,
  "status": "draft",
  "payload": {
    "source": "db+evplan",
    "scenario": "base",
    "alpha": 1.0,
    "gap_analysis": {
      "state_id": "93758946B23411113809708",
      "state_name": "Maharashtra",
      "active_evs": 883800.0,
      "demand_kwh_day": 1412345.6,
      "existing_stations": 3510,
      "existing_supply_kwh_day": 142300.5,
      "unmet_kwh_day": 1270045.1,
      "g_cap": 0.8992
    },
    "recommended_districts": [
      {
        "district_id": "76128533B67326016655833",
        "district_name": "Mumbai Suburban",
        "allocated_budget_inr": 15000000.0,
        "estimated_spend_inr": 14500000.0,
        "open_sites": 4,
        "new_units": 16,
        "added_kwh_day": 3240.5
      }
    ],
    "totals": {
      "open_sites": 12,
      "new_units": 48,
      "estimated_cost_inr": 48900000.0,
      "added_served_kwh_day": 9820.1,
      "leftover_budget_inr": 1100000.0
    },
    "preview_sites": []
  },
  "submitted_by": null,
  "submitted_at": null,
  "updated_at": "2026-12-15T17:10:00Z"
}
```

### `POST /proposals/{proposal_id}/submit` (Role: `state` owning the proposal)
Transitions `status` from `'draft'` -> `'submitted'` and logs to `app.audit_log`. Re-submitting returns `409 Conflict`.

---

## 3. MHI Dashboard (`GET /mhi/proposals`, `POST /mhi/budget-pool`, `POST /mhi/allocations`)

### `GET /mhi/proposals` (Role: `mhi` or `admin`)
Returns all states' proposals aggregated by state (`by_state`) plus full `proposals` list (`MHI` cannot modify any `'draft'` proposal -> `403`).

### `POST /mhi/budget-pool` (Role: `mhi` or `admin`)
**Request:**
```json
{
  "fiscal_year": "2026-27",
  "total_amount": 500000000.0
}
```

### `POST /mhi/allocations` (Role: `mhi` or `admin`)
Inside ONE atomic transaction: inserts `app.allocations`, marks linked submitted proposal `'accepted'`, enqueues `app.jobs(job_type='shortlist_sites', payload={allocation_id, state_id, approved_amount})`, and logs to `app.audit_log`.
**Request:**
```json
{
  "pool_id": "uuid",
  "proposal_id": "uuid",
  "state_id": "93758946B23411113809708",
  "approved_amount": 45000000.0
}
```
**Response (`201 Created`):**
```json
{
  "allocation_id": "uuid",
  "pool_id": "uuid",
  "proposal_id": "uuid",
  "state_id": "93758946B23411113809708",
  "state_name": "Maharashtra",
  "fiscal_year": "2026-27",
  "approved_amount": 45000000.0,
  "allocated_by": "uuid",
  "allocated_at": "2026-12-15T17:12:00Z",
  "shortlist_job_id": "uuid"
}
```

---

## 4. State Allocation Panel, DPR Download & Site Completion (`GET /state/allocation`, `GET /sites`, `GET /sites/{id}/dpr`, `PATCH /sites/{id}/status`)

### `GET /state/allocation` (Role: `state` -> own state only)
Returns `{ state_id, state_name, total_approved_amount, allocations: [...] }`.

### `GET /sites` (Role: `state` -> own state only via RLS; `mhi`/`admin` -> read-only all)
Each site item includes:
- `site_id`, `allocation_id`, `state_id`, `candidate_id`, `district_id`, `site_name`
- `latitude`, `longitude`, `status` (`shortlisted` | `approved` | `under_construction` | `completed`)
- `estimated_cost_inr`, `planned_config` (units, kW, tier, CapEx breakdown), `reasoning_scores` (7-factor MCDA scores + justification)
- `dpr_path` (`data_lake/dprs/<allocation_id>/<site_id>.pdf` -> download via `GET /sites/{site_id}/dpr`)
- `station_id` (populated once `'completed'`)

### `PATCH /sites/{site_id}/status` ("Approve" -> "Under Construction" -> "Mark Completed")
- **Authorization:** Only a `state` user of that site's `state_id` (`403` for non-state roles or cross-state; RLS enforced).
- **Valid step-by-step transitions only (`400` on skips):**
  1. `"shortlisted"` -> `"approved"`
  2. `"approved"` -> `"under_construction"`
  3. `"under_construction"` -> `"completed"`
- **Idempotency:** Calling `PATCH` with `{"status": "completed"}` on an already `"completed"` site returns `200 OK` with no duplicate `core.stations`, `core.charger_units`, or `recompute_state` job.
- **Request:**
```json
{
  "status": "completed",
  "station_name": "Optional Commissioned Station Name"
}
```
- **Side Effects in One Transaction on `'completed'`:**
  - Sets `completed_at` and `completed_by` on `app.sites`.
  - Computes deterministic `station_id = ST_<sha256(lat.5f|lon.5f|urja-x nodal officer)[:24]>` and upserts `core.stations (source='nodal_officer', status='completed_new')` + `core.charger_units` + `core.station_source_links`.
  - Links `app.sites.station_id`.
  - Writes `app.audit_log`.
  - Enqueues `app.jobs (job_type='recompute_state', payload={state_id, site_id, station_id})`.
