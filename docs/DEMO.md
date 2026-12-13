# Urja-X / EVPLAN Live Demo & Walkthrough Guide

## 1. Prerequisites
Ensure the `evplan` Conda environment (`Python 3.12`) and `web/node_modules` are installed:
```powershell
conda activate evplan
cd web ; npm install ; npm run build ; cd ..
```

## 2. Start Backend & Frontend (All-India 36-State Engine)
Start the FastAPI backend on port `8000` and Vite React UI on port `5173`:
```powershell
# Terminal 1 — FastAPI (All 36 States/UTs present data + MILP/Greedy/CVXPY engine)
C:\Users\<USER>\anaconda3\envs\evplan\python.exe -m uvicorn evplan.api.app:app --host 127.0.0.1 --port 8000

# Terminal 2 — Vite + React + MapLibre Dashboard
cd web
npm run dev
```
Open **`http://127.0.0.1:5173`** in your browser.

## 3. Recommended Interactive Demo Flow
1. **Present-Data National Baseline (All 36 States/UTs):**
   - Inspect the top KPI strip (`OBS`, `MODEL`, `ASSUM` provenance pills) displaying active EV population (`6.43M` BOVs across `1,372` RTOs), existing stations (`26,703` physical sites from `39,524` valid units), and present energy demand.
2. **Interactive Policy Sliders (`α`-Fairness & Budget):**
   - Sweep **National Budget** (`₹50 Cr – ₹2,000 Cr`) and **α-Fairness** (`0.0 Utilitarian -> 1.0 Nash Fair -> 2.0 Pro-Equity`), then click **Run 36-State Optimization**.
   - Verify the **I1–I4 Invariants Panel** turns green (`PASS` across Budget Conservation, Non-Negativity, Feasibility, and exact `Decimal` Ledger Roll-Up).
3. **Click Any State -> Hub/City -> Placed Site Drill-Down:**
   - Click any of India's 36 States/UTs on the MapLibre choropleth -> inspect its district/hub breakdown -> click an optimized green site marker to view exact charger mix (`AC_7_4` / `DC_30` / `DC_60`), component cost breakdown, **LP Shadow Dual (`kWh` marginal value)**, binding constraints, and counterfactual next-best sites.
4. **Scenario & α-Fairness Comparator + H4 Weights Audit:**
   - Switch tabs to **36-State Table & Scenario Lab** to compare `low / base / high` demand/cost scenarios across Gini & Atkinson equity indices, and **H4 Weights & Data Audit** to inspect the 4-stage box-constrained MCDA weights and quarantined records (`117` invalid raw charger coordinates).
