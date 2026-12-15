import React, { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Info } from "lucide-react";
import { uxApi } from "../api";
import { useAuth } from "../AuthContext";
import { CentralConsoleDrawer, type ConsoleTab } from "../components/CentralConsoleDrawer";
import { ContextSidebar } from "../components/ContextSidebar";
import { ControlRoomMap } from "../components/ControlRoomMap";
import { EvBootLoader } from "../components/EvBootLoader";
import { KpiRail } from "../components/KpiRail";
import { StrategyDrawer } from "../components/StrategyDrawer";
import { TopBar } from "../components/TopBar";
import type {
  AllocationPreview,
  MapLens,
  MonitorProgress,
  Proposal,
  ScenarioId,
  UxMeta,
  UxSummary,
} from "../types";

let bootPlayedThisLoad = false;

export const ControlRoom: React.FC = () => {
  const { user, logout } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const [showBootSplash, setShowBootSplash] = useState<boolean>(() => !bootPlayedThisLoad);

  const [meta, setMeta] = useState<UxMeta | null>(null);
  const [year, setYear] = useState<number>(2026);
  const [scenario, setScenario] = useState<ScenarioId>("base");
  const [compareMode, setCompareMode] = useState<boolean>(false);

  // Geographic drill-down state
  const [selectedStateCode, setSelectedStateCode] = useState<string | null>(null);
  const [selectedDistrictCode, setSelectedDistrictCode] = useState<string | null>(null);
  const [pinnedTarget, setPinnedTarget] = useState<{ level: "state" | "district"; id: string } | null>(
    null,
  );
  const [hoverTarget, setHoverTarget] = useState<{ level: "state" | "district"; id: string } | null>(
    null,
  );
  const [highlightedStateCode, setHighlightedStateCode] = useState<string | null>(null);

  // Data layers
  const [statesGeo, setStatesGeo] = useState<GeoJSON.FeatureCollection | null>(null);
  const [compareNowGeo, setCompareNowGeo] = useState<GeoJSON.FeatureCollection | null>(null);
  const [districtsGeo, setDistrictsGeo] = useState<GeoJSON.FeatureCollection | null>(null);
  const [chargersGeo, setChargersGeo] = useState<GeoJSON.FeatureCollection | null>(null);
  const [highwaysGeo, setHighwaysGeo] = useState<GeoJSON.FeatureCollection | null>(null);
  const [tollPlazas, setTollPlazas] = useState<Record<string, unknown>[]>([]);
  const [demandHexesGeo, setDemandHexesGeo] = useState<GeoJSON.FeatureCollection | null>(null);
  const [gapHexesGeo, setGapHexesGeo] = useState<GeoJSON.FeatureCollection | null>(null);
  const [policyGapsGeo, setPolicyGapsGeo] = useState<GeoJSON.FeatureCollection | null>(null);
  const [recommendedSitesGeo, setRecommendedSitesGeo] = useState<GeoJSON.FeatureCollection | null>(null);

  // Summaries (KPI rail shows selected level; right sidebar shows hovered or pinned)
  const [railSummary, setRailSummary] = useState<UxSummary | null>(null);
  const [railLoading, setRailLoading] = useState<boolean>(true);
  const [sidebarSummary, setSidebarSummary] = useState<UxSummary | null>(null);
  const [sidebarLoading, setSidebarLoading] = useState<boolean>(false);

  // Drawers, sidebar collapse & sync toast
  const [strategyOpen, setStrategyOpen] = useState(false);
  const [leftCollapsed, setLeftCollapsed] = useState(false);
  const [rightCollapsed, setRightCollapsed] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [syncStage, setSyncStage] = useState<string | null>(null);
  const [toastMsg, setToastMsg] = useState<string | null>(null);

  // Central Officer Mode
  const initialConsole = searchParams.get("console") as ConsoleTab | null;
  const [consoleOpen, setConsoleOpen] = useState<boolean>(Boolean(initialConsole));
  const [consoleTab, setConsoleTab] = useState<ConsoleTab>(initialConsole ?? "inbox");
  const [lens, setLens] = useState<MapLens>("disparity");
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [allocationPreview, setAllocationPreview] = useState<AllocationPreview | null>(null);
  const [monitorProgress, setMonitorProgress] = useState<MonitorProgress | null>(null);

  const prefetchedNowRef = useRef(false);

  // Initial load: meta + chargers + highways + tolls + states
  useEffect(() => {
    void uxApi.getMeta().then((m) => {
      setMeta(m);
      if (!prefetchedNowRef.current) {
        prefetchedNowRef.current = true;
        // Prefetch top states quietly for <100ms hover latency
        for (const s of m.states.slice(0, 12)) {
          uxApi.prefetchSummary("state", s.state_code, 2026, "base");
        }
      }
    });
    void uxApi.getChargersGeo().then(setChargersGeo).catch(() => {});
    void uxApi.getHighwaysGeo().then(setHighwaysGeo).catch(() => {});
    void uxApi
      .getTollPlazas()
      .then((res) => setTollPlazas(Array.isArray(res) ? res : res.plazas ?? []))
      .catch(() => {});
  }, []);

  // Open deep-linked central console ONLY when authenticated as CENTRAL_OFFICER
  useEffect(() => {
    const param = searchParams.get("console") as ConsoleTab | null;
    if (param && user?.role === "CENTRAL_OFFICER") {
      setConsoleTab(param);
      setConsoleOpen(true);
    }
    if (user?.role !== "CENTRAL_OFFICER") {
      setConsoleOpen(false);
      setLens("disparity");
    }
  }, [user, searchParams]);

  // Fetch states GeoJSON for active year & scenario
  useEffect(() => {
    const activeSc = year > 2026 ? scenario : "base";
    void uxApi.getStatesGeo(year, activeSc).then((gj) => {
      setStatesGeo(gj);
      if (year === 2026) setCompareNowGeo(gj);
    });
    if (year > 2026 && !compareNowGeo) {
      void uxApi.getStatesGeo(2026, "base").then(setCompareNowGeo);
    }
  }, [year, scenario]);

  // Fetch districts GeoJSON when state selected
  useEffect(() => {
    if (!selectedStateCode) {
      setDistrictsGeo(null);
      return;
    }
    const activeSc = year > 2026 ? scenario : "base";
    void uxApi.getDistrictsGeo(selectedStateCode, year, activeSc).then(setDistrictsGeo);
  }, [selectedStateCode, year, scenario]);

  // Fetch KPI rail summary for active drill-down scope
  useEffect(() => {
    const activeSc = year > 2026 ? scenario : "base";
    const level = selectedDistrictCode ? "district" : selectedStateCode ? "state" : "national";
    const id = selectedDistrictCode ?? selectedStateCode ?? null;
    setRailLoading(true);
    uxApi
      .getSummary(level, id, year, activeSc)
      .then(setRailSummary)
      .catch(() => {})
      .finally(() => setRailLoading(false));
  }, [selectedStateCode, selectedDistrictCode, year, scenario]);

  // Fetch right sidebar summary (hovered takes precedence over pinned if not pinned)
  const effectiveRightTarget = hoverTarget ?? pinnedTarget;
  useEffect(() => {
    if (!effectiveRightTarget) {
      setSidebarSummary(null);
      return;
    }
    const activeSc = year > 2026 ? scenario : "base";
    setSidebarLoading(true);
      uxApi
        .getSummary(effectiveRightTarget.level, effectiveRightTarget.id, year, activeSc)
        .then(setSidebarSummary)
        .catch(() => {})
        .finally(() => setSidebarLoading(false));
  }, [effectiveRightTarget?.level, effectiveRightTarget?.id, year, scenario]);

  // Fetch RecSys v2 map layers (demand hexes, gap hexes, red policy gaps, latest recommended sites) for active state
  useEffect(() => {
    if (!selectedStateCode) {
      setDemandHexesGeo(null);
      setGapHexesGeo(null);
      setPolicyGapsGeo(null);
      setRecommendedSitesGeo(null);
      return;
    }
    const v2Year = year >= 2030 ? 2030 : 2027;
    void uxApi
      .getStateGaps(selectedStateCode, v2Year, 1200)
      .then((res) => {
        setDemandHexesGeo(res.demand_hexes);
        setGapHexesGeo(res.gap_hexes);
        setPolicyGapsGeo(res.policy_gaps);
      })
      .catch(() => {});
    void uxApi
      .getStateCompliance(selectedStateCode)
      .then((comp) => {
        const rid = comp.latest_recommendation_run?.run_id;
        if (rid) {
          return uxApi.getRecommendGeoJson(rid).then(setRecommendedSitesGeo);
        }
        setRecommendedSitesGeo(null);
        return undefined;
      })
      .catch(() => {});
  }, [selectedStateCode, year]);

  // Esc key goes up one geographic level
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (strategyOpen) {
        setStrategyOpen(false);
        return;
      }
      if (selectedDistrictCode) {
        setSelectedDistrictCode(null);
        setPinnedTarget(selectedStateCode ? { level: "state", id: selectedStateCode } : null);
      } else if (selectedStateCode) {
        setSelectedStateCode(null);
        setPinnedTarget(null);
        setHoverTarget(null);
      } else {
        setPinnedTarget(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [selectedDistrictCode, selectedStateCode, strategyOpen]);

  const handleSelectState = useCallback((sc: string) => {
    setSelectedStateCode(sc);
    setSelectedDistrictCode(null);
    setPinnedTarget({ level: "state", id: sc });
    setRightCollapsed(false);
  }, []);

  const handleSelectDistrict = useCallback((dc: string) => {
    setSelectedDistrictCode(dc);
    setPinnedTarget({ level: "district", id: dc });
    setRightCollapsed(false);
  }, []);

  const handleResetNational = useCallback(() => {
    setSelectedDistrictCode(null);
    setSelectedStateCode(null);
    setPinnedTarget(null);
    setHoverTarget(null);
    setRightCollapsed(false);
  }, []);

  const handleSync = async () => {
    setSyncing(true);
    try {
      for (const st of ["Fetch", "Validate", "Deduplicate", "Recompute"]) {
        setSyncStage(st);
        await new Promise((r) => setTimeout(r, 220));
      }
      const res = await uxApi.triggerSyncStub();
      setToastMsg(res.message || "Connector not yet enabled");
    } catch {
      setToastMsg("Connector not yet enabled");
    } finally {
      setSyncStage(null);
      setSyncing(false);
      setTimeout(() => setToastMsg(null), 3500);
    }
  };

  const activeLevel = selectedDistrictCode ? "district" : selectedStateCode ? "state" : "national";
  const activeId = selectedDistrictCode ?? selectedStateCode ?? null;

  const leftInsetPx = leftCollapsed ? 0 : 288;
  const centralConsoleActive = user?.role === "CENTRAL_OFFICER" && consoleOpen;
  const contextRightVisible =
    !centralConsoleActive && !rightCollapsed && Boolean(sidebarSummary || sidebarLoading);
  const rightInsetPx = centralConsoleActive ? 384 : contextRightVisible ? 350 : 0;

  return (
    <div className="relative h-screen w-screen overflow-hidden bg-[#16141A] select-none">
      {showBootSplash && (
        <EvBootLoader
          ready={Boolean(statesGeo && railSummary)}
          onComplete={() => {
            bootPlayedThisLoad = true;
            setShowBootSplash(false);
          }}
        />
      )}

      {/* Full-bleed Official India Map */}
      <ControlRoomMap
        statesGeo={statesGeo}
        compareNowGeo={compareNowGeo}
        districtsGeo={districtsGeo}
        chargersGeo={chargersGeo}
        highwaysGeo={highwaysGeo}
        tollPlazas={tollPlazas}
        demandHexesGeo={demandHexesGeo}
        gapHexesGeo={gapHexesGeo}
        policyGapsGeo={policyGapsGeo}
        recommendedSitesGeo={recommendedSitesGeo}
        selectedStateCode={selectedStateCode}
        selectedDistrictCode={selectedDistrictCode}
        highlightedStateCode={highlightedStateCode}
        lens={user?.role === "CENTRAL_OFFICER" ? lens : "disparity"}
        proposals={proposals}
        allocationPreview={allocationPreview}
        monitorProgress={monitorProgress}
        compareMode={compareMode && year > 2026}
        year={year}
        leftInsetPx={leftInsetPx}
        rightInsetPx={rightInsetPx}
        onHoverRegion={(h) => setHoverTarget(h)}
        onSelectState={handleSelectState}
        onSelectDistrict={handleSelectDistrict}
        onResetNational={handleResetNational}
      />

      {/* Flush Boundary-Docked Sidebars + Compact Floating Center TopBar */}
      <div className="pointer-events-none absolute inset-0 z-10 overflow-hidden">
        {/* Compact Center Command Pill */}
        <div
          className="pointer-events-none absolute top-3 z-30 flex flex-col items-center gap-2 px-3 transition-[left,right] duration-200"
          style={{ left: `${leftInsetPx}px`, right: `${rightInsetPx}px` }}
        >
          <TopBar
            onSync={handleSync}
            syncing={syncing}
            syncStage={syncStage}
            user={user}
            onLogout={logout}
            lens={lens}
            onLensChange={(l) => setLens(l)}
            consoleOpen={consoleOpen}
            onToggleConsole={() => {
              const next = !consoleOpen;
              setConsoleOpen(next);
              if (next) setSearchParams({ console: consoleTab });
              else setSearchParams({});
            }}
          />

          {/* Thin Forecast Banner (hidden in Now/2026 mode) */}
          {year > 2026 && (
            <div className="pointer-events-auto ux-fade-up mx-auto w-fit rounded-full bg-sky-950/90 border border-sky-400/35 px-3.5 py-1 text-[11px] font-medium text-sky-200 shadow-lg flex items-center gap-2 tabular-nums">
              <Info className="h-3.5 w-3.5 text-sky-300" />
              <span>
                FORECAST {year} · <strong className="capitalize">{scenario}</strong> · ±
                {(railSummary?.forecast.backtest_wmape_pct ?? 5.8).toFixed(1)}% historical error margin
              </span>
            </div>
          )}
        </div>

        {/* Flush Left Sidebar (touches top, left & bottom borders) */}
        <KpiRail
          summary={railSummary}
          loading={railLoading}
          year={year}
          years={meta?.years ?? [2026, 2027, 2028, 2029, 2030, 2035]}
          scenario={scenario}
          compareMode={compareMode}
          collapsed={leftCollapsed}
          onToggleCollapse={() => setLeftCollapsed((c) => !c)}
          onYearChange={(y) => {
            setYear(y);
            if (y === 2026) setCompareMode(false);
          }}
          onScenarioChange={setScenario}
          onToggleCompare={() => setCompareMode((c) => !c)}
          onBreadcrumbIndia={handleResetNational}
          onBreadcrumbState={(sc) => handleSelectState(sc)}
        />

        {/* Flush Right Sidebar / Console Drawer (touches top, right & bottom borders) */}
        {centralConsoleActive ? (
          <CentralConsoleDrawer
            open={consoleOpen}
            tab={consoleTab}
            onTabChange={(t) => {
              setConsoleTab(t);
              setSearchParams({ console: t });
            }}
            onClose={() => {
              setConsoleOpen(false);
              setSearchParams({});
              setLens("disparity");
            }}
            year={year}
            scenario={scenario}
            onHighlightState={(sc) => setHighlightedStateCode(sc)}
            onLensChange={(l) => setLens(l)}
            onAllocationPreview={setAllocationPreview}
            onProposalsLoaded={setProposals}
            onProgressLoaded={setMonitorProgress}
          />
        ) : (
          <ContextSidebar
            summary={sidebarSummary}
            pinned={Boolean(pinnedTarget && !hoverTarget)}
            collapsed={rightCollapsed}
            loading={sidebarLoading}
            user={user}
            onUnpin={() => {
              setPinnedTarget(null);
              setRightCollapsed(false);
            }}
            onClose={() => {
              if (pinnedTarget) {
                setRightCollapsed(true);
                setHoverTarget(null);
              } else {
                setHoverTarget(null);
              }
            }}
            onExpand={() => setRightCollapsed(false)}
          />
        )}
      </div>

      {/* Auto-sync Stage / Stub Toast */}
      {(syncStage || toastMsg) && (
        <div className="ux-fade-up fixed bottom-16 left-1/2 -translate-x-1/2 z-50 rounded-full bg-[#1B1824]/95 border border-teal-400/40 px-4 py-1.5 text-xs font-medium text-[#F5F2EB] shadow-2xl">
          {syncStage ? `Syncing feeds · ${syncStage}...` : toastMsg}
        </div>
      )}

      {/* Strategy Drawer ("How we know") */}
      <StrategyDrawer
        open={strategyOpen}
        onClose={() => setStrategyOpen(false)}
        level={activeLevel}
        entityId={activeId}
        scenario={scenario}
      />
    </div>
  );
};
