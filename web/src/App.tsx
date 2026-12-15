import { useEffect, useRef, useState } from "react";
import {
  Activity,
  ArrowLeft,
  BarChart3,
  ChevronRight,
  Layers,
  Map as MapIcon,
  ShieldCheck,
  Sliders,
  Sparkles,
  TrendingUp,
  Zap,
} from "lucide-react";
import ForecastView from "./components/ForecastView";
import IndiaMap from "./components/IndiaMap";
import WorkflowPanel from "./components/WorkflowPanel";
import type {
  ChargerNeedResponse,
  ExistingCharger,
  HealthInfo,
  PlacedSiteRow,
  PlanCityRow,
  PlanStateRow,
  PlanSummary,
  ScenarioCompareRow,
  SiteExplain,
  StateGapRow,
  TrafficPlaza,
  WeightsData,
} from "./types";

const formatCr = (inr: number) => `₹${(inr / 1e7).toFixed(2)} Cr`;
const formatLakh = (inr: number) => `₹${(inr / 1e5).toFixed(2)} L`;

const NB_OPTIONS = [
  { id: "NB02", label: "NB02 Demand Model", fig: "g1_present_state_demand.png" },
  { id: "NB04", label: "NB04 National Gap Map", fig: "g2_state_capacity_gap.png" },
  { id: "NB13", label: "NB13 Solver Tournament (G7)", fig: "g7_tournament_profiles.png" },
  { id: "NB15", label: "NB15 36-State Allocation (G4)", fig: "g4_national_36state_allocation.png" },
  { id: "NB16", label: "NB16 Fairness Lorenz (G9)", fig: "g9_equity_efficiency_lorenz.png" },
  { id: "NB17", label: "NB17 Pareto Frontier (G5/G6)", fig: "g5_g6_pareto_and_accessibility.png" },
];

export default function App() {
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [statesGeojson, setStatesGeojson] = useState<GeoJSON.FeatureCollection | null>(null);
  const [districtsGeojson, setDistrictsGeojson] = useState<GeoJSON.FeatureCollection | null>(null);
  const [gapsStates, setGapsStates] = useState<StateGapRow[]>([]);
  const [allChargers, setAllChargers] = useState<ExistingCharger[]>([]);
  const [stateChargers, setStateChargers] = useState<ExistingCharger[] | null>(null);
  const [highwaysGeojson, setHighwaysGeojson] = useState<GeoJSON.FeatureCollection | null>(null);
  const [trafficPlazas, setTrafficPlazas] = useState<TrafficPlaza[]>([]);

  // Policy controls (live reactive with debounce)
  const [budgetCr, setBudgetCr] = useState(250);
  const [alpha, setAlpha] = useState(1.0);
  const [scenario, setScenario] = useState<"low" | "base" | "high">("base");
  const [targetYear, setTargetYear] = useState(2026);
  const [forecastPathway, setForecastPathway] = useState<"conservative" | "base" | "optimistic">("base");
  const [stateMaxShare, setStateMaxShare] = useState(0.35);
  const [colorMetric, setColorMetric] = useState<"gap" | "spend">("spend");
  const [basemapMode, setBasemapMode] = useState<"dark" | "street">("dark");
  const [showExisting, setShowExisting] = useState(true);
  const [showHighways, setShowHighways] = useState(true);
  const [mapExpanded, setMapExpanded] = useState(false);
  const [selectedExistingStation, setSelectedExistingStation] = useState<ExistingCharger | null>(null);
  const [activeTab, setActiveTab] = useState<"map" | "forecast" | "scenarios" | "audit" | "workflow">("map");
  const [chargerNeeds, setChargerNeeds] = useState<ChargerNeedResponse | null>(null);
  const [stateSearch, setStateSearch] = useState("");
  const [selectedNb, setSelectedNb] = useState(NB_OPTIONS[3]);

  // Hierarchical drill-down state: States -> Districts/Cities -> Sites -> Site Deep-Dive
  const [plan, setPlan] = useState<PlanSummary | null>(null);
  const [planStates, setPlanStates] = useState<PlanStateRow[]>([]);
  const [selectedState, setSelectedState] = useState<string | null>(null);
  const [cities, setCities] = useState<PlanCityRow[]>([]);
  const [selectedCity, setSelectedCity] = useState<string | null>(null);
  const [citySites, setCitySites] = useState<PlacedSiteRow[]>([]);
  const [selectedSite, setSelectedSite] = useState<SiteExplain | null>(null);

  // Scenarios, weights & audit
  const [comparisons, setComparisons] = useState<ScenarioCompareRow[]>([]);
  const [weightsData, setWeightsData] = useState<WeightsData | null>(null);
  const [qualityData, setQualityData] = useState<Record<string, unknown> | null>(null);
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const [dqDashboard, setDqDashboard] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const activeParamsRef = useRef({
    budgetCr: 250,
    scenario: "base",
    alpha: 1.0,
    stateMaxShare: 0.35,
    targetYear: 2026,
    forecastPathway: "base" as "conservative" | "base" | "optimistic",
  });
  const inFlightRef = useRef(false);
  const dirtyRef = useRef(false);

  const flushPlanQueue = async () => {
    if (inFlightRef.current) {
      dirtyRef.current = true;
      return;
    }
    inFlightRef.current = true;
    setLoading(true);
    setErrMsg(null);
    try {
      do {
        dirtyRef.current = false;
        const p = { ...activeParamsRef.current };
        const resp = await fetch("/v1/plans", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            budget_inr_cr: p.budgetCr,
            scenario: p.scenario,
            alpha: p.alpha,
            state_max_share: p.stateMaxShare,
            tier: "REAL",
            max_cities_per_state: 15,
            target_year: p.targetYear,
            forecast_pathway: p.forecastPathway,
          }),
        });
        if (!resp.ok) throw new Error(`Plan request failed (${resp.status})`);
        const summary: PlanSummary = await resp.json();
        setPlan(summary);

        const stResp = await fetch(`/v1/plans/${summary.plan_id}/states`);
        if (!stResp.ok) throw new Error(`States request failed (${stResp.status})`);
        const stJson = await stResp.json();
        const rows: PlanStateRow[] = (stJson.states ?? []).sort(
          (a: PlanStateRow, b: PlanStateRow) =>
            b.actual_spend_inr - a.actual_spend_inr || b.demand_kwh_day - a.demand_kwh_day
        );
        setPlanStates(rows);
      } while (dirtyRef.current);
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "Failed to run plan");
    } finally {
      inFlightRef.current = false;
      setLoading(false);
    }
  };

  // Initial parallel load: map layers + existing chargers + initial 250 Cr plan concurrently
  useEffect(() => {
    void flushPlanQueue();
    const loadStatic = async () => {
      try {
        const [hRes, gRes, mRes, cRes, wRes, qRes, dqdRes, nhRes, trRes] = await Promise.all([
          fetch("/v1/health"),
          fetch("/v1/gaps/states"),
          fetch("/v1/map/accessibility"),
          fetch("/v1/map/chargers?limit=27000"),
          fetch("/v1/methods/weights?setting=urban"),
          fetch("/v1/data/quality"),
          fetch("/data/quality/dashboard"),
          fetch("/v1/map/highways"),
          fetch("/v1/map/traffic"),
        ]);
        if (hRes.ok) setHealth(await hRes.json());
        if (gRes.ok) setGapsStates((await gRes.json()).states ?? []);
        if (mRes.ok) setStatesGeojson(await mRes.json());
        if (cRes.ok) setAllChargers((await cRes.json()).stations ?? []);
        if (wRes.ok) setWeightsData(await wRes.json());
        if (qRes.ok) setQualityData(await qRes.json());
        if (dqdRes.ok) setDqDashboard(await dqdRes.json());
        if (nhRes.ok) setHighwaysGeojson(await nhRes.json());
        if (trRes.ok) setTrafficPlazas((await trRes.json()).plazas ?? []);
      } catch (e) {
        setErrMsg(e instanceof Error ? e.message : "API boot error");
      }
    };
    void loadStatic();
  }, []);

  // Live automatic slider reactivity (~220ms debounce, serial queue guarantees final value always runs!)
  const mountedRef = useRef(false);
  useEffect(() => {
    activeParamsRef.current = { budgetCr, scenario, alpha, stateMaxShare, targetYear, forecastPathway };
    if (targetYear > 2026) {
      fetch(`/v1/forecast/charger-need?target_year=${targetYear}&pathway=${forecastPathway}`)
        .then((r) => (r.ok ? r.json() : null))
        .then((d: ChargerNeedResponse | null) => {
          if (d) setChargerNeeds(d);
        })
        .catch(() => {});
    } else {
      setChargerNeeds(null);
    }
    if (!mountedRef.current) {
      mountedRef.current = true;
      return;
    }
    const timer = setTimeout(() => {
      void flushPlanQueue();
    }, 220);
    return () => clearTimeout(timer);
  }, [budgetCr, alpha, stateMaxShare, scenario, targetYear, forecastPathway]);

  // When a State is selected (or Plan updates): refresh prioritized Districts list, District map overlay & exact State stations
  useEffect(() => {
    if (!plan || !selectedState) {
      setDistrictsGeojson(null);
      setCities([]);
      setStateChargers(null);
      return;
    }
    Promise.all([
      fetch(`/v1/plans/${plan.plan_id}/states/${encodeURIComponent(selectedState)}/cities`).then((r) => r.json()),
      fetch(`/v1/map/districts?state_code=${encodeURIComponent(selectedState)}&plan_id=${plan.plan_id}`).then((r) => r.json()),
      fetch(`/v1/map/chargers?state_code=${encodeURIComponent(selectedState)}&limit=10000`).then((r) => r.json()),
    ])
      .then(([cJson, dGeo, chJson]) => {
        const cList: PlanCityRow[] = (cJson.cities ?? []).sort(
          (a: PlanCityRow, b: PlanCityRow) => b.spend_inr - a.spend_inr || b.O1_delta_sigma - a.O1_delta_sigma
        );
        setCities(cList);
        setDistrictsGeojson(dGeo);
        setStateChargers(chJson.stations ?? null);
        // Keep selectedCity valid if still inside state
        if (selectedCity && !cList.some((c) => c.city_id === selectedCity)) {
          setSelectedCity(null);
          setSelectedSite(null);
        }
      })
      .catch(() => {});
  }, [plan, selectedState]);

  // When a District / City is selected: fetch prioritized site list (with real names & covariates)
  useEffect(() => {
    if (!plan || !selectedCity) {
      setCitySites([]);
      return;
    }
    fetch(`/v1/plans/${plan.plan_id}/cities/${encodeURIComponent(selectedCity)}/sites`)
      .then((r) => r.json())
      .then((j) => {
        const sList: PlacedSiteRow[] = j.sites ?? [];
        setCitySites(sList);
        if (selectedSite) {
          if (sList.some((s) => s.site_id === selectedSite.site_id)) {
            fetch(`/v1/plans/${plan.plan_id}/sites/${encodeURIComponent(selectedSite.site_id)}/explain`)
              .then((r) => (r.ok ? r.json() : null))
              .then((exp: SiteExplain | null) => {
                if (exp) setSelectedSite(exp);
              })
              .catch(() => {});
          } else {
            setSelectedSite(null);
          }
        }
      })
      .catch(() => {});
  }, [plan, selectedCity]);

  const handleSelectState = (sc: string) => {
    setSelectedState(sc);
    setSelectedCity(null);
    setSelectedSite(null);
    setActiveTab("map");
  };

  const handleSelectDistrict = (cityIdFromGeo: string, districtName: string) => {
    const matched =
      (cityIdFromGeo && cities.find((c) => c.city_id === cityIdFromGeo)) ||
      cities.find((c) => (c.district_name ?? c.city_id.split("::").pop() ?? "").toLowerCase() === districtName.toLowerCase()) ||
      cities[0];
    if (matched) {
      setSelectedCity(matched.city_id);
      setSelectedSite(null);
    }
  };

  const handleSelectSite = (siteId: string) => {
    if (!plan) return;
    fetch(`/v1/plans/${plan.plan_id}/sites/${encodeURIComponent(siteId)}/explain`)
      .then((r) => r.json())
      .then((exp: SiteExplain) => setSelectedSite(exp))
      .catch(() => {});
  };

  const handleCompareScenarios = async () => {
    setLoading(true);
    try {
      const resp = await fetch("/v1/scenarios/compare", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          budget_inr_cr: budgetCr,
          scenarios: ["low", "base", "high"],
          alphas: [0.0, 1.0, 2.0],
          tier: "REAL",
        }),
      });
      if (resp.ok) setComparisons((await resp.json()).comparisons ?? []);
    } finally {
      setLoading(false);
    }
  };

  const applyPreset = (bCr: number, al: number) => {
    setBudgetCr(bCr);
    setAlpha(al);
  };

  const totalEvs = gapsStates.reduce((acc, r) => acc + r.active_evs, 0);
  const totalDemandKwh = gapsStates.reduce((acc, r) => acc + r.demand_kwh_day, 0);
  const selectedStateInfo = planStates.find((s) => s.state_code === selectedState);
  const selectedCityInfo = cities.find((c) => c.city_id === selectedCity);
  const shownChargers = stateChargers ?? allChargers;
  const filteredStates = planStates.filter((s) =>
    (s.state_name ?? s.state_code).toLowerCase().includes(stateSearch.trim().toLowerCase())
  );

  // Drill-down step 1..4
  const step = selectedSite ? 4 : selectedCity ? 3 : selectedState ? 2 : 1;

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">
          <div>
            <h1>VIDYUTPATH ⚡</h1>
            <div style={{ fontSize: 11, color: "#8fa3bf" }}>
              Urja-X India • 36 States • 735 Districts
            </div>
          </div>
          <span className={`badge ${loading ? "assum" : "obs live-glow"}`}>
            {loading ? "SOLVING..." : "LIVE ●"}
          </span>
        </div>

        <div className="control-group">
          <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, fontWeight: 700 }}>
            <Sparkles size={14} color="#10b981" /> Budget Presets
          </div>
          <div className="preset-row">
            <button className={`pill-btn ${budgetCr === 150 ? "active" : ""}`} onClick={() => applyPreset(150, 1.0)}>
              ₹150 Cr
            </button>
            <button className={`pill-btn ${budgetCr === 250 ? "active" : ""}`} onClick={() => applyPreset(250, 1.0)}>
              ₹250 Cr
            </button>
            <button className={`pill-btn ${budgetCr === 1200 ? "active" : ""}`} onClick={() => applyPreset(1200, 1.5)}>
              ₹1,200 Cr
            </button>
          </div>
        </div>

        <div className="control-group">
          <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, fontWeight: 700 }}>
            <Sliders size={14} color="#38bdf8" /> Live Policy Controls
          </div>
          <label>
            <span>National Budget (Live)</span>
            <strong>₹{budgetCr.toLocaleString()} Cr</strong>
          </label>
          <input
            type="range"
            min={50}
            max={2000}
            step={50}
            value={budgetCr}
            onChange={(e) => setBudgetCr(Number(e.target.value))}
          />

          <label>
            <span>Fairness Policy α</span>
            <strong>{alpha.toFixed(1)}</strong>
          </label>
          <div className="preset-row">
            <button className={`pill-btn ${alpha === 0 ? "active" : ""}`} onClick={() => setAlpha(0.0)}>
              Efficiency 0
            </button>
            <button className={`pill-btn ${alpha === 1 ? "active" : ""}`} onClick={() => setAlpha(1.0)}>
              Nash Fair 1
            </button>
            <button className={`pill-btn ${alpha >= 2 ? "active" : ""}`} onClick={() => setAlpha(2.0)}>
              Equity 2
            </button>
          </div>
          <input
            type="range"
            min={0}
            max={2.5}
            step={0.5}
            value={alpha}
            onChange={(e) => setAlpha(Number(e.target.value))}
          />

          <label>
            <span>Max Share per State</span>
            <strong>{Math.round(stateMaxShare * 100)}%</strong>
          </label>
          <input
            type="range"
            min={0.15}
            max={0.60}
            step={0.05}
            value={stateMaxShare}
            onChange={(e) => setStateMaxShare(Number(e.target.value))}
          />

          <label>
            <span>Scenario</span>
          </label>
          <select value={scenario} onChange={(e) => setScenario(e.target.value as "low" | "base" | "high")}>
            <option value="low">Low (0.8× Fleet, 1.15× Cost)</option>
            <option value="base">Base (Present EV Fleet 1.0×)</option>
            <option value="high">High (1.25× Fleet, 0.90× Cost)</option>
          </select>

          <label>
            <span>Planning Horizon (Forecast)</span>
            <strong>{targetYear === 2026 ? "2026 Present" : `${targetYear} (${forecastPathway})`}</strong>
          </label>
          <select value={targetYear} onChange={(e) => setTargetYear(Number(e.target.value))}>
            <option value={2026}>2026 (Present Observed EVs)</option>
            <option value={2027}>2027 Forecast Horizon</option>
            <option value={2028}>2028 Forecast Horizon</option>
            <option value={2030}>2030 Forecast Horizon</option>
            <option value={2032}>2032 Forecast Horizon</option>
            <option value={2035}>2035 Long-Range Horizon</option>
          </select>
          {targetYear > 2026 && (
            <select
              value={forecastPathway}
              onChange={(e) =>
                setForecastPathway(e.target.value as "conservative" | "base" | "optimistic")
              }
            >
              <option value="conservative">Forecast: Conservative</option>
              <option value="base">Forecast: Base Ensemble</option>
              <option value="optimistic">Forecast: Optimistic</option>
            </select>
          )}
        </div>

        <div className="control-group">
          <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, fontWeight: 700 }}>
            <Layers size={14} /> Workspace Views
          </div>
          <button className={`tab ${activeTab === "map" ? "active" : ""}`} onClick={() => setActiveTab("map")}>
            <MapIcon size={14} /> Explorer Map & Drill-Down
          </button>
          <button className={`tab ${activeTab === "forecast" ? "active" : ""}`} onClick={() => setActiveTab("forecast")}>
            <TrendingUp size={14} /> EV Forecast Engine (2026–2035)
          </button>
          <button
            className={`tab ${activeTab === "scenarios" ? "active" : ""}`}
            onClick={() => {
              setActiveTab("scenarios");
              if (comparisons.length === 0) void handleCompareScenarios();
            }}
          >
            <Activity size={14} /> 36-State Table & Scenarios
          </button>
          <button className={`tab ${activeTab === "audit" ? "active" : ""}`} onClick={() => setActiveTab("audit")}>
            <ShieldCheck size={14} /> Weights, Data Audit & Graphs
          </button>
          <button className={`tab ${activeTab === "workflow" ? "active" : ""}`} onClick={() => setActiveTab("workflow")}>
            <Zap size={14} /> Nodal Officer & MHI Workflow
          </button>
        </div>

        {plan && (
          <div className="control-group" style={{ fontSize: 11 }}>
            <div style={{ fontWeight: 700, color: "#34d399" }}>Verified Math Invariants</div>
            <div className="inv-grid">
              {Object.entries(plan.invariants).map(([k, ok]) => (
                <div key={k} className="inv-pill" style={{ color: ok ? "#34d399" : "#ef4444" }}>
                  {k.split("_")[0]} {ok ? "✓" : "✕"}
                </div>
              ))}
            </div>
            <div style={{ color: "#8fa3bf" }}>
              Reconciled {plan.reconciliation_rounds} rnd(s) • <code>{plan.run_id}</code>
            </div>
          </div>
        )}
      </aside>

      <main className="main">
        {errMsg && (
          <div className="card" style={{ borderColor: "#ef4444", color: "#fca5a5" }}>
            {errMsg}
          </div>
        )}

        <div className="kpi-grid">
          <div className="kpi-card">
            <div className="kpi-title">
              <span>Existing Infra (Real)</span>
              <span className="badge obs">OBS</span>
            </div>
            <div className="kpi-value">{health ? `${health.n_existing_stations.toLocaleString()} Stns` : "26,703 Stns"}</div>
            <div className="kpi-sub">
              {health ? `${health.n_states} States • ${(totalEvs / 1e6).toFixed(2)}M EVs • ${health.n_valid_charger_units.toLocaleString()} units` : "Loading India infra..."}
            </div>
          </div>

          <div className="kpi-card">
            <div className="kpi-title">
              <span>{targetYear > 2026 ? `${targetYear} Forecast Demand` : "Present EV Demand"}</span>
              <span className="badge model">{targetYear > 2026 ? "FCST" : "MODEL"}</span>
            </div>
            <div className="kpi-value">
              {chargerNeeds
                ? `${(chargerNeeds.totals.projected_demand_kwh_day / 1e6).toFixed(2)} GWh/d`
                : `${(totalDemandKwh / 1e6).toFixed(2)} GWh/d`}
            </div>
            <div className="kpi-sub">
              {chargerNeeds
                ? `${(chargerNeeds.totals.projected_active_evs / 1e6).toFixed(1)}M EVs • Need ${chargerNeeds.totals.needed_total_chargers.toLocaleString()} chargers (${chargerNeeds.totals.needed_power_mw.toLocaleString()} MW)`
                : "Public charging demand (LEV + LMV + HD)"}
            </div>
          </div>

          <div className="kpi-card">
            <div className="kpi-title">
              <span>Deployed Plan Spend</span>
              <span className="badge assum">ASSUM</span>
            </div>
            <div className="kpi-value">{plan ? formatCr(plan.total_spend_inr) : "—"}</div>
            <div className="kpi-sub">
              {plan ? `${plan.n_funded_states}/36 states funded • ${plan.n_open_sites} hubs • ${plan.n_new_chargers.toLocaleString()} chargers` : "Optimizing..."}
            </div>
          </div>

          <div className="kpi-card">
            <div className="kpi-title">
              <span>Added Demand Served</span>
              <span className="badge model">MODEL</span>
            </div>
            <div className="kpi-value">
              {plan ? `+${Math.round(plan.total_added_kwh_day).toLocaleString()} kWh/d` : "—"}
            </div>
            <div className="kpi-sub">
              {plan ? `Unspent slack: ${formatLakh(plan.residual_unspent_inr)}` : ""}
            </div>
          </div>
        </div>

        {activeTab === "map" && (
          <div className={`workspace-split ${mapExpanded ? "expanded" : ""}`}>
            <div className="card" style={{ padding: 8 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6, flexWrap: "wrap", gap: 6 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <h2 style={{ margin: 0 }}>All-India Infrastructure & Optimization Map</h2>
                  {selectedStateInfo && (
                    <span className="badge model">
                      {selectedStateInfo.state_name ?? selectedStateInfo.state_code}
                      {selectedCityInfo ? ` › ${selectedCityInfo.district_name ?? selectedCityInfo.city_id.split("::").pop()}` : ""}
                    </span>
                  )}
                </div>
                <div style={{ display: "flex", gap: 8, alignItems: "center", fontSize: 12 }}>
                  <select value={colorMetric} onChange={(e) => setColorMetric(e.target.value as "gap" | "spend")} style={{ width: "auto" }}>
                    <option value="spend">Color: Plan Spend (₹)</option>
                    <option value="gap">Color: Demand Gap (%)</option>
                  </select>
                  <select value={basemapMode} onChange={(e) => setBasemapMode(e.target.value as "dark" | "street")} style={{ width: "auto" }}>
                    <option value="dark">Basemap: Dark</option>
                    <option value="street">Basemap: Streets</option>
                  </select>
                  <label style={{ display: "flex", alignItems: "center", gap: 5, whiteSpace: "nowrap", cursor: "pointer" }}>
                    <input type="checkbox" checked={showExisting} onChange={(e) => setShowExisting(e.target.checked)} style={{ width: "auto" }} />
                    Existing ({shownChargers.length.toLocaleString()})
                  </label>
                  <label style={{ display: "flex", alignItems: "center", gap: 5, whiteSpace: "nowrap", cursor: "pointer" }}>
                    <input type="checkbox" checked={showHighways} onChange={(e) => setShowHighways(e.target.checked)} style={{ width: "auto" }} />
                    NH & Tolls
                  </label>
                  <button
                    className={`pill-btn ${mapExpanded ? "active" : ""}`}
                    style={{ width: "auto", padding: "4px 10px" }}
                    onClick={() => setMapExpanded((v) => !v)}
                  >
                    {mapExpanded ? "⤡ Split View" : "⤢ Expand Map"}
                  </button>
                </div>
              </div>
              <IndiaMap
                statesGeojson={statesGeojson}
                districtsGeojson={districtsGeojson}
                highwaysGeojson={highwaysGeojson}
                trafficPlazas={trafficPlazas}
                planStates={planStates}
                citySites={citySites}
                existingChargers={shownChargers}
                showExisting={showExisting}
                showHighways={showHighways}
                basemapMode={basemapMode}
                isExpanded={mapExpanded}
                colorMetric={colorMetric}
                selectedState={selectedState}
                selectedCity={selectedCity}
                selectedSiteId={selectedSite?.site_id ?? null}
                onSelectState={handleSelectState}
                onSelectDistrict={handleSelectDistrict}
                onSelectSite={handleSelectSite}
                onSelectExistingStation={(st) => setSelectedExistingStation(st)}
                onResetIndia={() => {
                  setSelectedState(null);
                  setSelectedCity(null);
                  setSelectedSite(null);
                  setSelectedExistingStation(null);
                }}
              />
            </div>

            <div className="card" style={{ display: "flex", flexDirection: "column", gap: 12, maxHeight: "calc(100vh - 155px)", overflowY: "auto" }}>
              {selectedExistingStation && (
                <div className="mini-box" style={{ borderColor: "rgba(245,158,11,0.5)", background: "rgba(245,158,11,0.08)" }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <strong style={{ color: "#fbbf24" }}>
                      ⚡ {selectedExistingStation.operator || "Existing Station"}{selectedExistingStation.govt_private ? ` (${selectedExistingStation.govt_private})` : ""}
                    </strong>
                    <button
                      className="pill-btn"
                      style={{ width: "auto", padding: "2px 8px" }}
                      onClick={() => setSelectedExistingStation(null)}
                    >
                      ✕
                    </button>
                  </div>
                  <div style={{ fontSize: 11.5, marginTop: 4, color: "#f8fafc" }}>
                    {selectedExistingStation.station_name || selectedExistingStation.station_id}
                  </div>
                  <div style={{ fontSize: 11, color: "#94a3b8", marginTop: 2 }}>
                    {[selectedExistingStation.city_village, selectedExistingStation.district_raw, selectedExistingStation.state_code].filter(Boolean).join(", ")} • GPS: <code>{selectedExistingStation.lat.toFixed(4)}, {selectedExistingStation.lon.toFixed(4)}</code>
                  </div>
                  <div style={{ fontSize: 11, color: "#fde68a", marginTop: 4 }}>
                    {selectedExistingStation.charger_summary || `${selectedExistingStation.total_connectors ?? 1} connectors`} • {Math.round(selectedExistingStation.total_power_kw ?? 0)} kW • Supply: <strong>{Math.round(selectedExistingStation.effective_supply_kwh_day ?? 0)} kWh/d</strong>
                  </div>
                </div>
              )}
              {/* 4-Step Interactive Drill-Down Stepper */}
              <div className="stepper">
                <span
                  className={`step-chip ${step === 1 ? "active" : ""}`}
                  onClick={() => {
                    setSelectedState(null);
                    setSelectedCity(null);
                    setSelectedSite(null);
                  }}
                >
                  ① States ({planStates.length})
                </span>
                {selectedState && (
                  <>
                    <ChevronRight size={13} color="#64748b" />
                    <span
                      className={`step-chip ${step === 2 ? "active" : ""}`}
                      onClick={() => {
                        setSelectedCity(null);
                        setSelectedSite(null);
                      }}
                    >
                      ② Districts ({cities.length})
                    </span>
                  </>
                )}
                {selectedCity && (
                  <>
                    <ChevronRight size={13} color="#64748b" />
                    <span
                      className={`step-chip ${step === 3 ? "active" : ""}`}
                      onClick={() => setSelectedSite(null)}
                    >
                      ③ Sites ({citySites.filter((s) => s.is_open).length})
                    </span>
                  </>
                )}
                {selectedSite && (
                  <>
                    <ChevronRight size={13} color="#64748b" />
                    <span className="step-chip active">④ Detail</span>
                  </>
                )}
              </div>

              {/* STEP 1: PRIORITIZED STATE LIST */}
              {step === 1 && (
                <>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <h2 style={{ margin: 0 }}>Prioritised States (Click to Drill In)</h2>
                    <input
                      type="text"
                      placeholder="Filter state..."
                      value={stateSearch}
                      onChange={(e) => setStateSearch(e.target.value)}
                      style={{ width: 135 }}
                    />
                  </div>
                  <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                    {filteredStates.map((st, idx) => (
                      <div key={st.state_code} className="list-item" onClick={() => handleSelectState(st.state_code)}>
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                          <div>
                            <span className={`rank-num ${st.actual_spend_inr > 0 && idx < 5 ? "top" : ""}`}>{idx + 1}</span>
                            <strong>{st.state_name ?? st.state_code}</strong>
                          </div>
                          <strong style={{ color: st.actual_spend_inr > 0 ? "#34d399" : "#64748b" }}>
                            {formatCr(st.actual_spend_inr)}
                          </strong>
                        </div>
                        <div style={{ fontSize: 11, color: "#94a3b8", marginTop: 4, display: "flex", justifyContent: "space-between" }}>
                          <span>{st.open_sites} sites • {st.new_units} chargers • +{Math.round(st.added_served_kwh_day).toLocaleString()} kWh/d</span>
                          <span>{(st.service_ratio_after * 100).toFixed(1)}% served</span>
                        </div>
                      </div>
                    ))}
                  </div>
                </>
              )}

              {/* STEP 2: PRIORITIZED CITIES / DISTRICTS INSIDE STATE */}
              {step === 2 && selectedStateInfo && (
                <>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <button
                      className="pill-btn"
                      style={{ width: "auto", padding: "5px 10px", display: "flex", alignItems: "center", gap: 4 }}
                      onClick={() => setSelectedState(null)}
                    >
                      <ArrowLeft size={12} /> All 36 States
                    </button>
                    <span className="badge obs">{formatCr(selectedStateInfo.actual_spend_inr)} Allocated</span>
                  </div>
                  <h2 style={{ margin: "2px 0 0 0" }}>
                    Prioritised Districts in {selectedStateInfo.state_name ?? selectedStateInfo.state_code}
                  </h2>
                  <div style={{ fontSize: 11.5, color: "#94a3b8" }}>
                    Click any district on the map or below to inspect prioritised sites:
                  </div>
                  <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                    {cities.map((c, idx) => (
                      <div key={c.city_id} className="list-item" onClick={() => setSelectedCity(c.city_id)}>
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                          <div>
                            <span className={`rank-num ${c.spend_inr > 0 ? "top" : ""}`}>{idx + 1}</span>
                            <strong>{c.district_name ?? c.city_id.split("::").pop()}</strong>
                          </div>
                          <strong style={{ color: c.spend_inr > 0 ? "#34d399" : "#64748b" }}>
                            {formatCr(c.spend_inr)}
                          </strong>
                        </div>
                        <div style={{ fontSize: 11, color: "#94a3b8", marginTop: 4, display: "flex", justifyContent: "space-between" }}>
                          <span>Existing: {c.existing_stations ?? 0} stns • Plan: {c.open_sites} sites ({c.new_units} units)</span>
                          <span>+{Math.round(c.O1_delta_sigma).toLocaleString()} kWh/d</span>
                        </div>
                      </div>
                    ))}
                  </div>
                </>
              )}

              {/* STEP 3: PRIORITIZED SITES INSIDE DISTRICT */}
              {step === 3 && selectedCityInfo && (
                <>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <button
                      className="pill-btn"
                      style={{ width: "auto", padding: "5px 10px", display: "flex", alignItems: "center", gap: 4 }}
                      onClick={() => setSelectedCity(null)}
                    >
                      <ArrowLeft size={12} /> All Districts in {selectedStateInfo?.state_name ?? selectedState}
                    </button>
                    <span className="badge model">{formatCr(selectedCityInfo.spend_inr)}</span>
                  </div>
                  <h2 style={{ margin: "2px 0 0 0" }}>
                    Prioritised Sites — {selectedCityInfo.district_name ?? selectedCityInfo.city_id.split("::").pop()}
                  </h2>
                  <div style={{ fontSize: 11.5, color: "#94a3b8" }}>
                    Real candidate POIs ranked by marginal energy gain & grid economics. Click any site for complete factor breakdown:
                  </div>
                  <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                    {citySites.map((s) => (
                      <div
                        key={s.site_id}
                        className={`list-item ${s.is_open ? "selected" : ""}`}
                        onClick={() => handleSelectSite(s.site_id)}
                      >
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                          <div>
                            <span className={`rank-num ${s.is_open ? "top" : ""}`}>#{s.priority_rank}</span>
                            <strong>{s.site_name}</strong>
                          </div>
                          {s.is_open ? (
                            <span className="badge obs">★ Selected • {formatLakh(s.spend_inr)}</span>
                          ) : (
                            <span className="badge">Candidate</span>
                          )}
                        </div>
                        <div style={{ fontSize: 11, color: "#cbd5e1", marginTop: 4 }}>
                          {s.parcel_type.replace("_", " ").toUpperCase()} •{" "}
                          {s.is_open
                            ? Object.entries(s.charger_mix).map(([k, v]) => `${v}×${k}`).join(", ") + ` (Tier ${s.grid_tier})`
                            : `Substation ${Math.round(s.grid_dist_m)}m • Spare ${Math.round(s.spare_kw)} kW`}
                        </div>
                        {s.is_open && (
                          <div style={{ fontSize: 11, color: "#7dd3fc", marginTop: 3 }}>
                            +{Math.round(s.marginal_sigma_kwh).toLocaleString()} kWh/d • Efficiency: <strong>{s.efficiency_kwh_per_lakh.toFixed(1)} kWh/₹1L</strong>
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </>
              )}

              {/* STEP 4: DETAILED SITE RECOMMENDATION BREAKDOWN */}
              {step === 4 && selectedSite && (
                <>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <button
                      className="pill-btn"
                      style={{ width: "auto", padding: "5px 10px", display: "flex", alignItems: "center", gap: 4 }}
                      onClick={() => setSelectedSite(null)}
                    >
                      <ArrowLeft size={12} /> Sites in {selectedCityInfo?.district_name ?? "District"}
                    </button>
                    <span className={`badge ${selectedSite.is_open ? "obs" : "assum"}`}>
                      {selectedSite.is_open ? "★ RECOMMENDED SITE" : "UNCHOSEN ALTERNATIVE"}
                    </span>
                  </div>

                  <div>
                    <h2 style={{ margin: "2px 0", fontSize: 16 }}>{selectedSite.site_name}</h2>
                    <div style={{ fontSize: 11.5, color: "#94a3b8" }}>
                      {selectedSite.parcel_type.replace("_", " ").toUpperCase()} • GPS:{" "}
                      <code>{selectedSite.lat.toFixed(4)}, {selectedSite.lon.toFixed(4)}</code>
                    </div>
                  </div>

                  {selectedSite.is_open && (
                    <div className="mini-box" style={{ borderColor: "rgba(16,185,129,0.45)", background: "rgba(16,185,129,0.08)" }}>
                      <div style={{ display: "flex", justifyContent: "space-between", fontWeight: 700, color: "#34d399" }}>
                        <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                          <Zap size={13} /> Recommended Hardware & Grid Sizing
                        </span>
                        <span>{formatLakh(selectedSite.site_cost_inr)}</span>
                      </div>
                      <div style={{ marginTop: 4, fontSize: 12.5, fontWeight: 700 }}>
                        {Object.entries(selectedSite.charger_mix).map(([k, v]) => `${v} × ${k}`).join(" + ")} • Grid Tier {selectedSite.grid_tier} ({selectedSite.bays_max} max bays)
                      </div>
                      <div style={{ marginTop: 4, color: "#7dd3fc" }}>
                        Added Demand Served: <strong>+{Math.round(selectedSite.marginal_sigma_kwh).toLocaleString()} kWh/d</strong> • Efficiency: <strong>{selectedSite.marginal_gain_per_lakh_inr.toFixed(1)} kWh/₹1L</strong>
                      </div>
                      <div style={{ marginTop: 3, color: "#cbd5e1" }}>
                        LP Shadow Price (Dual Value): <strong>{selectedSite.lp_dual_per_kwh.toFixed(3)} kWh/kWh</strong>
                      </div>
                    </div>
                  )}

                  {selectedSite.recommendation_reasons && selectedSite.recommendation_reasons.length > 0 && (
                    <div className="mini-box" style={{ borderColor: "rgba(56,189,248,0.4)", background: "rgba(56,189,248,0.07)" }}>
                      <div style={{ fontWeight: 700, color: "#7dd3fc", marginBottom: 4 }}>Why This Site Was Prioritized (Real Data Drivers)</div>
                      <ul style={{ margin: "4px 0 0 16px", padding: 0, fontSize: 11.5, color: "#e2e8f0", lineHeight: 1.45 }}>
                        {selectedSite.recommendation_reasons.map((r, i) => (
                          <li key={i} style={{ marginBottom: 3 }}>{r}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {/* Financial Ledger Breakdown */}
                  {selectedSite.is_open && (
                    <div className="mini-box">
                      <div style={{ fontWeight: 700, marginBottom: 6 }}>Cost Breakdown (Decimal Ledger Verified I4)</div>
                      {Object.entries(selectedSite.cost_breakdown_inr).map(([k, val]) => (
                        <div key={k} style={{ display: "flex", justifyContent: "space-between", marginTop: 3, color: "#cbd5e1" }}>
                          <span style={{ textTransform: "capitalize" }}>{k.replace("_inr", "").replace(/_/g, " ")}</span>
                          <strong>{formatLakh(val)}</strong>
                        </div>
                      ))}
                    </div>
                  )}

                  {/* Real Observed Spatial & Infrastructure Covariates */}
                  <div className="metric-grid-2">
                    <div className="mini-box">
                      <div style={{ color: "#8fa3bf" }}>Substation Distance</div>
                      <strong style={{ fontSize: 14 }}>{Math.round(selectedSite.grid_dist_m).toLocaleString()} m</strong>
                    </div>
                    <div className="mini-box">
                      <div style={{ color: "#8fa3bf" }}>Spare Feeder Est.</div>
                      <strong style={{ fontSize: 14 }}>{Math.round(selectedSite.spare_kw)} kW</strong>
                    </div>
                    <div className="mini-box">
                      <div style={{ color: "#8fa3bf" }}>WorldPop Pop Density</div>
                      <strong style={{ fontSize: 14 }}>{Math.round(selectedSite.pop_density_km2).toLocaleString()} /km²</strong>
                    </div>
                    <div className="mini-box">
                      <div style={{ color: "#8fa3bf" }}>FASTag Highway Flow</div>
                      <strong style={{ fontSize: 14 }}>{Math.round(selectedSite.nearest_toll_daily_pcu).toLocaleString()} PCU/d</strong>
                    </div>
                  </div>

                  {/* 7-Factor MCDA Score Breakdown */}
                  <div className="mini-box">
                    <div style={{ fontWeight: 700, marginBottom: 6 }}>Why Selected: 7-Factor Site Score Drivers</div>
                    {Object.entries(selectedSite.factor_scores).map(([fac, val]) => (
                      <div key={fac} style={{ marginBottom: 5 }}>
                        <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11, marginBottom: 2 }}>
                          <span style={{ textTransform: "capitalize" }}>{fac.replace(/_/g, " ")}</span>
                          <strong>{Math.round(val * 100)} / 100</strong>
                        </div>
                        <div className="bar-track">
                          <div className="bar-fill" style={{ width: `${Math.min(100, Math.round(val * 100))}%` }} />
                        </div>
                      </div>
                    ))}
                    <div style={{ marginTop: 6, color: "#94a3b8", fontSize: 11 }}>
                      Binding Constraints: {selectedSite.binding_constraints.join(", ") || "None"}
                    </div>
                  </div>

                  {/* Counterfactual Next-Best Alternatives */}
                  {selectedSite.alternatives.length > 0 && (
                    <div className="mini-box">
                      <div style={{ fontWeight: 700, color: "#7dd3fc", marginBottom: 4 }}>Counterfactual Next-Best Alternatives in District</div>
                      {selectedSite.alternatives.map((alt) => (
                        <div key={alt.site_id} style={{ display: "flex", justifyContent: "space-between", marginTop: 4, fontSize: 11 }}>
                          <span>{alt.site_name ?? alt.site_id}</span>
                          <span>{alt.gain_per_lakh_inr.toFixed(1)} kWh/₹1L</span>
                        </div>
                      ))}
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        )}

        {activeTab === "forecast" && (
          <ForecastView
            initialYear={targetYear}
            initialPathway={forecastPathway}
            onApplyHorizonToPlanner={(yr, pw) => {
              setTargetYear(yr);
              setForecastPathway(pw);
              setActiveTab("map");
            }}
          />
        )}

        {activeTab === "scenarios" && (
          <>
            <div className="card">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
                <h2 style={{ margin: 0 }}>Scenario × α-Fairness Comparator (All 36 States/UTs)</h2>
                <button className="primary" disabled={loading} onClick={handleCompareScenarios}>
                  {loading ? "Computing..." : "Recompute Matrix"}
                </button>
              </div>
              <table>
                <thead>
                  <tr>
                    <th>Scenario</th>
                    <th>α</th>
                    <th>Funded States</th>
                    <th>Spend</th>
                    <th>Added kWh/d</th>
                    <th>Gini ↓</th>
                    <th>Atkinson ↓</th>
                  </tr>
                </thead>
                <tbody>
                  {comparisons.map((r) => (
                    <tr key={`${r.scenario}-${r.alpha}`}>
                      <td style={{ textTransform: "capitalize" }}><strong>{r.scenario}</strong></td>
                      <td>{r.alpha.toFixed(1)}</td>
                      <td>{r.funded_states}/36</td>
                      <td>{formatCr(r.total_spend_inr)}</td>
                      <td>+{Math.round(r.total_added_kwh_day).toLocaleString()}</td>
                      <td>{r.gini_service_ratio.toFixed(3)}</td>
                      <td>{r.atkinson_service_ratio.toFixed(3)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="card">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
                <h2 style={{ margin: 0 }}>All 36 States/UTs Leaderboard (Click State to Inspect Map & Districts)</h2>
                <input
                  type="text"
                  placeholder="Filter state name..."
                  value={stateSearch}
                  onChange={(e) => setStateSearch(e.target.value)}
                  style={{ width: 220 }}
                />
              </div>
              <div style={{ maxHeight: 380, overflowY: "auto" }}>
                <table>
                  <thead>
                    <tr>
                      <th>Rank</th>
                      <th>State / UT</th>
                      <th>Demand (kWh/d)</th>
                      <th>Existing Σ₀</th>
                      <th>Allocated</th>
                      <th>Sites / Units</th>
                      <th>+Served (kWh/d)</th>
                      <th style={{ width: 150 }}>Service Ratio After</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredStates.map((st, idx) => (
                      <tr key={st.state_code} className="clickable" onClick={() => handleSelectState(st.state_code)}>
                        <td>#{idx + 1}</td>
                        <td><strong>{st.state_name ?? st.state_code}</strong></td>
                        <td>{Math.round(st.demand_kwh_day).toLocaleString()}</td>
                        <td>{Math.round(st.sigma_0_kwh_day).toLocaleString()}</td>
                        <td>{formatCr(st.actual_spend_inr)}</td>
                        <td>{st.open_sites} / {st.new_units}</td>
                        <td>+{Math.round(st.added_served_kwh_day).toLocaleString()}</td>
                        <td>
                          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                            <div className="bar-track">
                              <div className="bar-fill" style={{ width: `${Math.min(100, st.service_ratio_after * 100)}%` }} />
                            </div>
                            <span>{(st.service_ratio_after * 100).toFixed(1)}%</span>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </>
        )}

        {activeTab === "audit" && (
          <>
            <div className="workspace-split">
              <div className="card">
                <h2>H4 4-Stage MCDA Weights <span className="badge model">MODEL</span></h2>
                {weightsData && (
                  <table>
                    <thead>
                      <tr>
                        <th>Criterion</th>
                        <th>ROC Prior</th>
                        <th>Pooled CRITIC</th>
                        <th>H4 Final</th>
                        <th style={{ width: 130 }}>Weight Bar</th>
                      </tr>
                    </thead>
                    <tbody>
                      {weightsData.criteria.map((c) => (
                        <tr key={c}>
                          <td style={{ textTransform: "capitalize" }}>{c.replace(/_/g, " ")}</td>
                          <td>{(weightsData.h4_prior_roc[c] * 100).toFixed(1)}%</td>
                          <td>{(weightsData.h4_obj_critic[c] * 100).toFixed(1)}%</td>
                          <td><strong>{(weightsData.h4_final[c] * 100).toFixed(1)}%</strong></td>
                          <td>
                            <div className="bar-track">
                              <div className="bar-fill" style={{ width: `${Math.min(100, weightsData.h4_final[c] * 250)}%` }} />
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>

              <div className="card">
                <h2>Real Data Quality &amp; Reconciliation Dashboard <span className="badge obs">OBS</span></h2>
                {dqDashboard ? (
                  <div style={{ display: "flex", flexDirection: "column", gap: 10, fontSize: 12 }}>
                    <div className="mini-box">
                      <strong>Stations by Status:</strong>{" "}
                      {Object.entries(dqDashboard.station_status_and_changes?.by_status ?? {})
                        .map(([k, v]) => `${k}: ${Number(v).toLocaleString()}`)
                        .join(" • ")}{" "}
                      | <strong>Dedupe Merges:</strong>{" "}
                      {Number(dqDashboard.dedupe_merges?.total_extra_rows_merged ?? 0).toLocaleString()} extra rows across{" "}
                      {Number(dqDashboard.dedupe_merges?.total_audit_clusters ?? 0).toLocaleString()} clusters
                    </div>
                    <div className="mini-box">
                      <strong>EV Reconciliation:</strong> Mapped RTOs {dqDashboard.ev_reconciliation?.mapped_rtos ?? 0} / Unmapped{" "}
                      {dqDashboard.ev_reconciliation?.unmapped_rtos ?? 0} | States &gt;5% gap:{" "}
                      {(dqDashboard.ev_reconciliation?.states_over_5pct_gap ?? []).length}
                    </div>
                    <div style={{ maxHeight: 160, overflowY: "auto" }}>
                      <table>
                        <thead>
                          <tr>
                            <th>Quarantine Reason</th>
                            <th>Count</th>
                          </tr>
                        </thead>
                        <tbody>
                          {Object.entries(dqDashboard.quarantine?.by_reason ?? {}).map(([r, c]) => (
                            <tr key={r}>
                              <td>{r}</td>
                              <td>{Number(c).toLocaleString()}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <div style={{ maxHeight: 180, overflowY: "auto" }}>
                      <table>
                        <thead>
                          <tr>
                            <th>Core Table / MV</th>
                            <th>Rows</th>
                          </tr>
                        </thead>
                        <tbody>
                          {Object.entries(dqDashboard.core_row_counts ?? {}).map(([t, c]) => (
                            <tr key={t}>
                              <td>{t}</td>
                              <td>{Number(c).toLocaleString()}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <div style={{ maxHeight: 160, overflowY: "auto" }}>
                      <table>
                        <thead>
                          <tr>
                            <th>Source</th>
                            <th>Rows</th>
                            <th>Age (h)</th>
                          </tr>
                        </thead>
                        <tbody>
                          {Object.entries(dqDashboard.freshness_per_source ?? {}).map(([s, meta]) => {
                            const metaObj = (meta ?? {}) as Record<string, unknown>;
                            return (
                              <tr key={s}>
                                <td>{s}</td>
                                <td>{Number(metaObj.row_count ?? 0).toLocaleString()}</td>
                                <td>{String(metaObj.age_hours ?? "—")}</td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>
                ) : (
                  qualityData && (
                    <pre style={{ fontSize: 11, background: "#080e17", padding: 12, borderRadius: 10, overflowX: "auto", maxHeight: 300 }}>
                      {JSON.stringify(qualityData, null, 2)}
                    </pre>
                  )
                )}
              </div>
            </div>

            <div className="card">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
                <h2 style={{ margin: 0, display: "flex", alignItems: "center", gap: 6 }}>
                  <BarChart3 size={16} color="#38bdf8" /> Saved Notebook Verification Figures (`NB02–NB17`)
                </h2>
                <select
                  value={selectedNb.id}
                  onChange={(e) => {
                    const found = NB_OPTIONS.find((n) => n.id === e.target.value);
                    if (found) setSelectedNb(found);
                  }}
                  style={{ width: 260 }}
                >
                  {NB_OPTIONS.map((n) => (
                    <option key={n.id} value={n.id}>{n.label}</option>
                  ))}
                </select>
              </div>
              <div style={{ textAlign: "center", background: "#080e17", padding: 12, borderRadius: 10 }}>
                <img
                  src={`/v1/experiments/${selectedNb.id}/figs/${selectedNb.fig}`}
                  alt={selectedNb.label}
                  style={{ maxWidth: "100%", maxHeight: 440, borderRadius: 8 }}
                />
              </div>
            </div>
          </>
        )}

        {activeTab === "workflow" && <WorkflowPanel />}
      </main>
    </div>
  );
}
