import React, { useState } from "react";
import {
  Calendar,
  ChevronDown,
  ChevronRight,
  Columns2,
  MapPin,
  PanelLeftClose,
} from "lucide-react";
import type { ScenarioId, UxSummary } from "../types";
import { fmtCompact, fmtEnergy, useAnimatedNumber } from "../utils";
import { MetricInfoButton } from "./MetricInfoButton";

interface KpiRailProps {
  summary: UxSummary | null;
  loading: boolean;
  year: number;
  years: number[];
  scenario: ScenarioId;
  compareMode: boolean;
  collapsed?: boolean;
  onToggleCollapse?: () => void;
  onYearChange: (y: number) => void;
  onScenarioChange: (s: ScenarioId) => void;
  onToggleCompare: () => void;
  onBreadcrumbIndia: () => void;
  onBreadcrumbState: (stateCode: string) => void;
}

export const KpiRail: React.FC<KpiRailProps> = ({
  summary,
  loading,
  year,
  years,
  scenario,
  compareMode,
  collapsed: controlledCollapsed,
  onToggleCollapse,
  onYearChange,
  onScenarioChange,
  onToggleCompare,
  onBreadcrumbIndia,
  onBreadcrumbState,
}) => {
  const [internalCollapsed, setInternalCollapsed] = useState(false);
  const collapsed = controlledCollapsed ?? internalCollapsed;
  const toggleCollapse = onToggleCollapse ?? (() => setInternalCollapsed((c) => !c));

  const animEvs = useAnimatedNumber(summary?.evs ?? 0, 700);
  const animChargers = useAnimatedNumber(summary?.existing_chargers ?? 0, 700);
  const animSupply = useAnimatedNumber(summary?.effective_supply_kwh_day ?? 0, 700);
  const animDemand = useAnimatedNumber(summary?.demand_kwh_day ?? 0, 700);
  const animGap = useAnimatedNumber(summary?.gap_pct ?? 0, 700);

  if (collapsed) {
    return (
      <button
        type="button"
        onClick={toggleCollapse}
        title="Open metrics sidebar"
        className="pointer-events-auto absolute top-3 left-0 z-20 ux-panel flex items-center gap-1.5 rounded-l-none rounded-r-xl border-l-0 px-3 py-2 text-xs font-semibold text-[#F5F2EB] hover:border-teal-400/50 transition-colors"
      >
        <ChevronRight className="h-4 w-4 text-[#2DD4BF]" />
        <span>Metrics</span>
      </button>
    );
  }

  const acCount = summary ? summary.chargers_by_type.ac_slow + summary.chargers_by_type.ac_fast : 0;
  const dcCount = summary ? summary.chargers_by_type.dc_fast + summary.chargers_by_type.dc_ultra : 0;
  const acPct = summary && summary.existing_chargers > 0 ? (acCount / summary.existing_chargers) * 100 : 0;
  const dcPct = summary && summary.existing_chargers > 0 ? (dcCount / summary.existing_chargers) * 100 : 0;
  const isForecast = year > 2026;

  return (
    <aside className="pointer-events-auto absolute top-0 left-0 bottom-0 z-20 w-[288px] max-w-[85vw] h-full ux-panel rounded-none border-y-0 border-l-0 border-r border-white/15 p-3.5 flex flex-col gap-3 overflow-y-auto">
      {/* Location Header & Breadcrumb */}
      <div className="pb-2.5 border-b border-white/15">
        <div className="flex items-center justify-between gap-2">
          <nav aria-label="Geographic breadcrumb" className="flex flex-wrap items-center gap-1 text-[11px] font-medium">
            <button
              type="button"
              onClick={onBreadcrumbIndia}
              className={`rounded-md px-1.5 py-0.5 transition-colors ${
                summary?.level === "national"
                  ? "bg-teal-500/20 text-[#5EEAD4] font-semibold"
                  : "bg-white/10 text-[#E5E0EA] hover:text-white"
              }`}
            >
              India
            </button>
            {summary && summary.level !== "national" && summary.state_code && (
              <>
                <ChevronRight className="h-3 w-3 text-[#B8B1BE]" />
                <button
                  type="button"
                  onClick={() => onBreadcrumbState(summary.state_code!)}
                  className={`rounded-md px-1.5 py-0.5 truncate max-w-[120px] transition-colors ${
                    summary.level === "state"
                      ? "bg-teal-500/20 text-[#5EEAD4] font-semibold"
                      : "bg-white/10 text-[#E5E0EA] hover:text-white"
                  }`}
                >
                  {summary.level === "state" ? summary.name : summary.state_name ?? summary.iso_code}
                </button>
              </>
            )}
          </nav>
          <button
            type="button"
            onClick={toggleCollapse}
            aria-label="Close left sidebar"
            title="Close sidebar"
            className="rounded-lg p-1 text-[#B8B1BE] hover:text-[#F5F2EB] hover:bg-white/10 transition-colors"
          >
            <PanelLeftClose className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-2 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <MapPin className="h-4 w-4 text-[#2DD4BF] shrink-0" />
            <h2 className="text-base font-bold tracking-tight text-[#F5F2EB] truncate">
              {summary?.name ?? "All India"}
            </h2>
          </div>
          {summary && (
            <span className="shrink-0 rounded-md bg-white/[0.08] px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-[#D8D3DE]">
              {summary.unit_label}
            </span>
          )}
        </div>
      </div>

      {/* Sleek Horizon Year Dropdown + Contextual Scenario Controls */}
      <div className="rounded-xl bg-[#16141A]/90 border border-white/10 p-2.5 space-y-2">
        <div className="flex items-center justify-between text-[10.5px] font-semibold uppercase tracking-wider text-[#C4BDCA]">
          <span className="flex items-center gap-1.5">
            <Calendar className="h-3.5 w-3.5 text-[#2DD4BF]" />
            <span>Planning Horizon</span>
          </span>
        </div>

        <div className="relative">
          <select
            aria-label="Select planning year"
            value={year}
            onChange={(e) => onYearChange(Number(e.target.value))}
            className="w-full appearance-none rounded-lg bg-[#231F2C] border border-white/15 px-3 py-2 pr-8 text-xs font-semibold text-[#F5F2EB] tabular-nums focus:border-[#2DD4BF] focus:outline-none cursor-pointer hover:border-teal-400/45 transition-colors"
          >
            {years.map((y) => (
              <option key={y} value={y} className="bg-[#1C1924] text-[#F5F2EB]">
                {y === 2026 ? "Now — Present Baseline" : `${y} Forecast Horizon`}
              </option>
            ))}
          </select>
          <ChevronDown className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-[#2DD4BF]" />
        </div>

        {isForecast && (
          <div className="ux-fade-up flex items-center justify-between gap-1.5 pt-0.5">
            <div
              role="group"
              aria-label="Forecast scenario"
              className="flex flex-1 items-center rounded-lg bg-[#231F2C] p-0.5 border border-white/10"
            >
              {(["low", "base", "high"] as ScenarioId[]).map((sc) => (
                <button
                  key={sc}
                  type="button"
                  onClick={() => onScenarioChange(sc)}
                  className={`flex-1 py-1 text-[11px] font-medium capitalize rounded-md transition-all ${
                    scenario === sc
                      ? "bg-[#2DD4BF] text-[#16141A] font-semibold"
                      : "text-[#B8B1BE] hover:text-[#F5F2EB]"
                  }`}
                >
                  {sc}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={onToggleCompare}
              title="Compare Present vs Forecast"
              className={`flex items-center gap-1 rounded-lg px-2 py-1.5 text-[11px] font-medium border transition-colors ${
                compareMode
                  ? "border-teal-400/60 bg-teal-500/20 text-[#5EEAD4]"
                  : "border-white/15 bg-[#231F2C] text-[#D8D3DE] hover:text-[#F5F2EB]"
              }`}
            >
              <Columns2 className="h-3.5 w-3.5" />
            </button>
          </div>
        )}
      </div>

      {loading && !summary ? (
        <div className="space-y-2.5 animate-pulse">
          {[1, 2, 3, 4, 5].map((i) => (
            <div key={i} className="h-18 rounded-xl bg-white/5" />
          ))}
        </div>
      ) : summary ? (
        <div className="flex flex-col gap-2.5">
          {/* 1. Active EV Fleet */}
          <div className="rounded-xl bg-[#16141A]/85 border border-white/10 p-3 transition-colors hover:border-white/20">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[#C4BDCA]">
              <span>Active EV Fleet</span>
              <MetricInfoButton
                align="right"
                spec={{
                  title: "Active EV Fleet",
                  summary:
                    "Cumulative operational electric vehicles across 2W, 3W, 4W, and Heavy-Duty segments.",
                  formula: summary.is_forecast
                    ? "Fleet(t) = Present Stock × Growth Multiplier(t, scenario)"
                    : "Fleet = Validated VAHAN & RTO EV Registrations",
                  sourceNote: "Source: VAHAN 4 & OpenCity telemetry",
                }}
              />
            </div>
            <div className="mt-1.5 flex items-baseline justify-between gap-2">
              <span className="text-2xl font-bold tracking-tight text-[#F5F2EB] tabular-nums">
                {fmtCompact(animEvs)}
              </span>
              {summary.is_forecast && (
                <span className="text-[11px] font-semibold text-sky-300 tabular-nums">
                  Now {fmtCompact(summary.evs_now)} (+{summary.evs_delta_pct}%)
                </span>
              )}
            </div>
          </div>

          {/* 2. Existing Chargers + Crisp Split Bar */}
          <div className="rounded-xl bg-[#16141A]/85 border border-white/10 p-3 transition-colors hover:border-white/20">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[#C4BDCA]">
              <span>Existing Chargers</span>
              <MetricInfoButton
                align="right"
                spec={{
                  title: "Existing Public Chargers",
                  summary:
                    "Physical public charging stations deduplicated across national CPO registries and OpenStreetMap.",
                  formula: "Total = AC Slow (≤11 kW) + AC Fast (12–43 kW) + DC Fast + DC Ultra",
                  sourceNote: "Source: BEE Registry & OSM Overpass",
                }}
              />
            </div>
            <div className="mt-1.5 flex items-baseline justify-between">
              <span className="text-2xl font-bold tracking-tight text-[#F5F2EB] tabular-nums">
                {Math.round(animChargers).toLocaleString("en-IN")}
              </span>
              <span className="text-[11px] font-medium text-[#D8D3DE] tabular-nums">
                {acCount.toLocaleString("en-IN")} AC · {dcCount.toLocaleString("en-IN")} DC
              </span>
            </div>
            <div className="mt-2 h-2 w-full rounded-full bg-white/10 overflow-hidden flex">
              <div
                className="h-full bg-[#38BDF8] transition-all duration-500"
                style={{ width: `${acPct}%` }}
              />
              <div
                className="h-full bg-[#FACC15] transition-all duration-500"
                style={{ width: `${dcPct}%` }}
              />
            </div>
          </div>

          {/* 3. Effective Supply Capacity */}
          <div className="rounded-xl bg-[#16141A]/85 border border-white/10 p-3 transition-colors hover:border-white/20">
            <div className="flex items-center justify-between gap-1 text-[11px] font-semibold uppercase tracking-wider text-[#C4BDCA]">
              <span>Effective Supply</span>
              <MetricInfoButton
                align="right"
                spec={{
                  title: "Effective Charging Supply Capacity",
                  summary:
                    "Maximum usable daily energy deliverable under realistic charger efficiency, uptime, and peak-hour concurrency.",
                  formula: "Supply = Sum(Rated kW × Efficiency × Uptime × Peak Hours)",
                  sourceNote: "Capacity estimate (not metered CPO kWh sessions)",
                }}
              />
            </div>
            <div className="mt-1.5 text-xl font-bold tracking-tight text-[#5EEAD4] tabular-nums">
              {fmtEnergy(animSupply)}
            </div>
            <div className="text-[11px] text-[#B8B1BE] mt-0.5">Usable daily network output</div>
          </div>

          {/* 4. Public EV Demand */}
          <div className="rounded-xl bg-[#16141A]/85 border border-white/10 p-3 transition-colors hover:border-white/20">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[#C4BDCA]">
              <span>Public EV Demand</span>
              <MetricInfoButton
                align="right"
                spec={{
                  title: "Public EV Charging Demand",
                  summary:
                    "Daily public grid energy required by active EVs after excluding private/home charging share.",
                  formula: "Demand = Sum(Vehicles × Daily km × kWh/km × Public Share)",
                  sourceNote: "Weighted across LEV (2W/3W), LMV (4W), and Heavy-Duty",
                }}
              />
            </div>
            <div className="mt-1.5 flex items-baseline justify-between gap-2">
              <span className="text-xl font-bold tracking-tight text-[#F5F2EB] tabular-nums">
                {fmtEnergy(animDemand)}
              </span>
              {summary.is_forecast && (
                <span className="text-[10.5px] font-medium text-amber-300 tabular-nums">
                  Now {fmtEnergy(summary.demand_now_kwh_day)}
                </span>
              )}
            </div>
          </div>

          {/* 5. Disparity Index */}
          <div className="rounded-xl bg-[#16141A]/85 border border-white/10 p-3 transition-colors hover:border-white/20">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[#C4BDCA]">
              <span>Disparity Index</span>
              <MetricInfoButton
                align="right"
                spec={{
                  title: "Composite Disparity Index",
                  summary:
                    "Weighted stress score (0% well-supplied to 100% severe deficit) combining capacity shortfall, geographic blind spots, and charger access.",
                  formula: "Index = (0.55 × Capacity Deficit) + (0.25 × Coverage Gap) + (0.20 × Accessibility)",
                  liveBreakdown: `0.55(${summary.gap_decomposition.capacity.toFixed(1)}%) + 0.25(${summary.gap_decomposition.coverage.toFixed(1)}%) + 0.20(${summary.gap_decomposition.accessibility.toFixed(1)}%) = ${summary.gap_pct.toFixed(1)}%`,
                }}
              />
            </div>
            <div className="mt-1.5 flex items-baseline justify-between gap-2">
              <span
                className={`text-2xl font-extrabold tracking-tight tabular-nums ${
                  animGap >= 65
                    ? "text-[#FB7185]"
                    : animGap >= 40
                      ? "text-[#FBBF24]"
                      : "text-[#5EEAD4]"
                }`}
              >
                {animGap.toFixed(1)}%
              </span>
              {summary.is_forecast && summary.gap_delta_pts !== 0 && (
                <span
                  className={`rounded-md px-1.5 py-0.5 text-[10.5px] font-semibold tabular-nums ${
                    summary.gap_delta_pts > 0
                      ? "bg-rose-500/20 text-rose-300"
                      : "bg-emerald-500/20 text-emerald-300"
                  }`}
                >
                  {summary.gap_delta_pts > 0 ? "+" : ""}
                  {summary.gap_delta_pts} pts
                </span>
              )}
            </div>
          </div>

          {summary.level !== "national" && (
            <div className="text-[10.5px] text-[#B8B1BE] text-right pt-0.5">
              Press <kbd className="rounded bg-white/10 px-1 py-0.5 text-[10px] text-[#F5F2EB]">Esc</kbd> to step up
            </div>
          )}
        </div>
      ) : null}
    </aside>
  );
};
