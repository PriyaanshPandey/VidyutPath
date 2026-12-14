import React, { useState } from "react";
import { ChevronLeft, ChevronRight, MapPin } from "lucide-react";
import type { UxSummary } from "../types";
import { fmtCompact, fmtEnergy, useAnimatedNumber } from "../utils";
import { MetricInfoButton } from "./MetricInfoButton";

interface KpiRailProps {
  summary: UxSummary | null;
  loading: boolean;
  onBreadcrumbIndia: () => void;
  onBreadcrumbState: (stateCode: string) => void;
}

export const KpiRail: React.FC<KpiRailProps> = ({
  summary,
  loading,
  onBreadcrumbIndia,
  onBreadcrumbState,
}) => {
  const [collapsed, setCollapsed] = useState(false);

  const animEvs = useAnimatedNumber(summary?.evs ?? 0, 700);
  const animChargers = useAnimatedNumber(summary?.existing_chargers ?? 0, 700);
  const animSupply = useAnimatedNumber(summary?.effective_supply_kwh_day ?? 0, 700);
  const animDemand = useAnimatedNumber(summary?.demand_kwh_day ?? 0, 700);
  const animGap = useAnimatedNumber(summary?.gap_pct ?? 0, 700);

  if (collapsed) {
    return (
      <button
        type="button"
        onClick={() => setCollapsed(false)}
        className="pointer-events-auto ux-panel flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-semibold text-[#F5F2EB] hover:border-teal-400/40 transition-colors"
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

  return (
    <aside className="pointer-events-auto w-72 ux-panel rounded-2xl p-3.5 flex flex-col gap-3 max-h-[calc(100vh-116px)] overflow-y-auto">
      {/* Clear Location Header & Breadcrumb */}
      <div className="pb-2.5 border-b border-white/10">
        <div className="flex items-center justify-between gap-2">
          <nav aria-label="Geographic breadcrumb" className="flex flex-wrap items-center gap-1 text-[11px] font-medium">
            <button
              type="button"
              onClick={onBreadcrumbIndia}
              className={`rounded-md px-1.5 py-0.5 transition-colors ${
                summary?.level === "national"
                  ? "bg-teal-500/15 text-[#2DD4BF] font-semibold"
                  : "bg-white/5 text-[#D8D3DE] hover:text-white"
              }`}
            >
              India
            </button>
            {summary && summary.level !== "national" && summary.state_code && (
              <>
                <ChevronRight className="h-3 w-3 text-[#A69FA8]" />
                <button
                  type="button"
                  onClick={() => onBreadcrumbState(summary.state_code!)}
                  className={`rounded-md px-1.5 py-0.5 truncate max-w-[120px] transition-colors ${
                    summary.level === "state"
                      ? "bg-teal-500/15 text-[#2DD4BF] font-semibold"
                      : "bg-white/5 text-[#D8D3DE] hover:text-white"
                  }`}
                >
                  {summary.level === "state" ? summary.name : summary.state_name ?? summary.iso_code}
                </button>
              </>
            )}
          </nav>
          <button
            type="button"
            onClick={() => setCollapsed(true)}
            aria-label="Collapse metrics rail"
            className="rounded-lg p-1 text-[#A69FA8] hover:text-[#F5F2EB] hover:bg-white/5"
          >
            <ChevronLeft className="h-4 w-4" />
          </button>
        </div>

        {/* Prominent Active Region Heading */}
        <div className="mt-2 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <MapPin className="h-4 w-4 text-[#2DD4BF] shrink-0" />
            <h2 className="text-base font-bold tracking-tight text-[#F5F2EB] truncate">
              {summary?.name ?? "All India"}
            </h2>
          </div>
          {summary && (
            <span className="shrink-0 rounded-md bg-white/[0.06] px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-[#A69FA8]">
              {summary.unit_label}
            </span>
          )}
        </div>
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
          <div className="rounded-xl bg-[#16141A]/80 border border-white/[0.08] p-3 transition-colors hover:border-white/15">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[#A69FA8]">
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
          <div className="rounded-xl bg-[#16141A]/80 border border-white/[0.08] p-3 transition-colors hover:border-white/15">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[#A69FA8]">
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
              <span className="text-[11px] text-[#A69FA8] tabular-nums">
                {acCount.toLocaleString("en-IN")} AC · {dcCount.toLocaleString("en-IN")} DC
              </span>
            </div>
            <div className="mt-2 h-2 w-full rounded-full bg-white/[0.07] overflow-hidden flex">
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
          <div className="rounded-xl bg-[#16141A]/80 border border-white/[0.08] p-3 transition-colors hover:border-white/15">
            <div className="flex items-center justify-between gap-1 text-[11px] font-semibold uppercase tracking-wider text-[#A69FA8]">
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
            <div className="mt-1.5 text-xl font-bold tracking-tight text-[#00D4C6] tabular-nums">
              {fmtEnergy(animSupply)}
            </div>
            <div className="text-[11px] text-[#A69FA8] mt-0.5">Usable daily network output</div>
          </div>

          {/* 4. Public EV Demand */}
          <div className="rounded-xl bg-[#16141A]/80 border border-white/[0.08] p-3 transition-colors hover:border-white/15">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[#A69FA8]">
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
          <div className="rounded-xl bg-[#16141A]/80 border border-white/[0.08] p-3 transition-colors hover:border-white/15">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[#A69FA8]">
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
                    ? "text-[#F43F5E]"
                    : animGap >= 40
                      ? "text-[#F59E0B]"
                      : "text-[#00D4C6]"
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
            <div className="text-[10.5px] text-[#A69FA8] text-right pt-0.5">
              Press <kbd className="rounded bg-white/10 px-1 py-0.5 text-[10px] text-[#F5F2EB]">Esc</kbd> to step up
            </div>
          )}
        </div>
      ) : null}
    </aside>
  );
};
