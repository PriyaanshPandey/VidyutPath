# VidyutPath (Urja-X) — All-India EV Charging Infrastructure & Growth Forecast Engine

**Flow:** `INDIA (36 States/UTs) → DISTRICTS (735 ADM2) → REAL POI SITES → OPTIMAL CHARGER MIX & EXPLANATION`

VidyutPath is a full-India geospatial optimization, demand estimation, and 2026–2035 EV growth forecasting system. Built on observed VAHAN vehicle registrations (`6.40M+` active EVs), `26,703` physical EV charging stations (`39,524` valid units), `1.67M` power-grid nodes, OpenStreetMap POIs & National Highways, WorldPop population density, VIIRS night-lights, and `866` IHMCL FASTag toll plazas.

---

## Quick Start (How to Run)

### 1. Clone with Git LFS (Required for Large Datasets)
Large GIS, electricity grid, and precomputed planner files are tracked with **Git LFS**. Make sure Git LFS is installed before cloning:

```powershell
git lfs install
git clone https://github.com/PriyaanshPandey/VidyutPath.git
cd VidyutPath
git lfs pull
```

### 2. Setup Python Backend Environment
Using **Conda** (recommended, Python 3.11+):
```powershell
conda create -n evplan python=3.12 -y
conda activate evplan
pip install -e ".[dev]"
```

### 3. Setup Frontend Dashboard (`web/`)
Requires **Node.js 18+**:
```powershell
cd web
npm install
cd ..
```

### 4. Run the Application
Open **two terminals** from the project root:

**Terminal 1 — FastAPI Optimization & Forecast API (`http://127.0.0.1:8000`):**
```powershell
conda activate evplan
uvicorn evplan.api.app:app --host 127.0.0.1 --port 8000
```

**Terminal 2 — Interactive React + MapLibre Dashboard (`http://localhost:5173`):**
```powershell
cd web
npm run dev
```

Then open **`http://localhost:5173/`** in your browser.

---

## Key Features
- **All-India Interactive Map & 4-Step Drill-Down:**
  - Explore all **36 States/UTs**, drill into **735 Districts**, inspect real **National Highways & 866 FASTag Toll Plazas**, click any of **`26,703` existing chargers** (operator, sector, street address, connectors, kW rating), and rank real POI candidate sites (`fuel pumps`, `parking`, `malls`, `bus stations`) with full CapEx, HiGHS LP shadow duals, and 7-factor MCDA explanations.
- **Live Budget & Equity Controls:**
  - Adjust **National Budget (`₹50–₹2,000 Cr`)**, **α-Fairness Policy (`0.0` Utilitarian → `1.0` Nash Fair → `2.0+` Equity)**, **State Share Cap**, and **Planning Horizon (`2026 Present` or `2027–2035 Forecast`)** with strict mathematical invariants (`I1–I4`: Budget Conservation, Non-Negativity, Feasibility, Exact `Decimal` Ledger Roll-up).
- **EV Growth Forecasting Engine (`2014–2035`):**
  - Dedicated **`EV Forecast Engine (2026–2035)`** tab with historical monthly flow/stock (`2014–2026`), ETS + Prophet + Global ML ensemble projections (`80%` / `95%` prediction intervals, `Conservative` / `Base` / `Optimistic` pathways), **AC + DC Charger Need Predictor**, and `725`-district EV share allocation.
  - Optional standalone Streamlit viewer (if `streamlit` is installed):
    ```powershell
    streamlit run forecast_engine/app.py
    ```

---

## Tests & Code Checks
```powershell
conda activate evplan
ruff check evplan tests
ruff format --check evplan tests
mypy evplan
pytest -q
```

---

## Project Structure
```text
VidyutPath/
├── evplan/               # Core Python package (data, spatial, demand, gap, placement, alloc_city/state, forecast, api)
├── forecast_engine/      # India EV Growth Forecasting notebook, Streamlit app & 2014–2035 parquet artifacts
├── web/                  # React + TypeScript + Vite + MapLibre GL interactive dashboard
├── config/               # YAML configuration (policy, costs, charger types, scenarios, solver, weights, paths)
├── data/                 # India ADM1/ADM2 GeoJSON boundaries & cached parquet/pkl snapshots (Git LFS)
├── Electricity-Data/     # 1.67M India grid substations/poles & transmission lines (Git LFS)
├── EV-Charger/           # 39,641 raw public EV charger records across India
├── EV-Population/        # WorldPop 1km raster + VAHAN 2014–2026 RTO EV registrations
├── EV-NightLights/       # NOAA/VIIRS 500m radiance GeoTIFF
├── EV-Roads/             # India OSM highways, NH corridors & POIs (Git LFS)
├── Trafic data/          # IHMCL FASTag national highway toll traffic
├── notebooks/            # Executable Jupyter analysis notebooks (01–21) + companion scripts/
├── docs/                 # Architecture, Methodology, API Design, Data Dictionary, Experiments, Audit & Demo guides
└── tests/                # Unit, math, optimization, budget invariant, spatial, performance & E2E API tests
```
