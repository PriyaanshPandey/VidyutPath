import React from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, ChevronLeft, MapPin, PinOff, TrendingUp, X, Zap } from "lucide-react";
import type { AuthUser, UxSummary } from "../types";
import { fmtCompact, fmtCrore, fmtEnergy } from "../utils";
import { MetricInfoButton } from "./MetricInfoButton";

interface ContextSidebarProps {
  summary: UxSummary | null;
  pinned: boolean;
  collapsed?: boolean;
  loading: boolean;
  user: AuthUser | null;
  onUnpin: () => void;
  onClose: () => void;
  onExpand?: () => void;
}

export const ContextSidebar: React.FC<ContextSidebarProps> = ({
  summary,
  pinned,
  collapsed = false,
  loading,
  user,
  onUnpin,
  onClose,
  onExpand,
}) => {
  const navigate = useNavigate();

  if (collapsed && pinned && summary) {
    return (
      <button
        type="button"
        onClick={onExpand}
        title="Open region details sidebar"
        className="pointer-events-auto absolute top-3 right-0 z-20 ux-panel flex items-center gap-1.5 rounded-r-none rounded-l-xl border-r-0 px-3 py-2 text-xs font-semibold text-[#F5F2EB] hover:border-teal-400/50 transition-colors"
      >
        <ChevronLeft className="h-4 w-4 text-[#2DD4BF]" />
        <span className="max-w-[140px] truncate">{summary.name}</span>
      </button>
    );
  }

  if (collapsed || (!summary && !loading)) return null;

  const supDemRatio =
    summary && summary.demand_kwh_day > 0
      ? Math.min(100, (summary.effective_supply_kwh_day / summary.demand_kwh_day) * 100)
      : 100;

  const handleOpenWorkspace = () => {
    const targetIso = summary?.iso_code || summary?.state_code || "";
    if (!user) {
      navigate(targetIso ? `/login?next=/state/${targetIso}` : "/login");
      return;
    }
    if (user.role === "STATE_OFFICER") {
      navigate(`/state/${user.iso_code || user.state_code}`);
      return;
    }
    if (user.role === "CENTRAL_OFFICER") {
      navigate("/?console=inbox");
    }
  };

  const hasForecastRange =
    summary &&
    (summary.is_forecast || summary.forecast.p10_evs !== summary.forecast.p90_evs);

  return (
    <aside className="pointer-events-auto ux-slide-right absolute top-0 right-0 bottom-0 z-20 w-[350px] max-w-[85vw] h-full ux-panel rounded-none border-y-0 border-r-0 border-l border-white/15 px-4 pb-4 pt-0 flex flex-col gap-3 overflow-y-auto">
      {loading && !summary ? (
        <div className="space-y-3 pt-4 animate-pulse">
          <div className="h-6 w-48 rounded bg-white/10" />
          <div className="h-24 rounded-xl bg-white/5" />
          <div className="h-24 rounded-xl bg-white/5" />
        </div>
      ) : summary ? (
        <>
          {/* Sticky High-Contrast Location Header + Close Option */}
          <div className="sticky top-0 z-10 -mx-4 px-4 pt-3.5 pb-2.5 bg-[#1B1824]/95 backdrop-blur-md flex items-start justify-between gap-2 border-b border-white/15">
            <div className="min-w-0">
              <div className="flex items-center gap-1.5">
                <span className="rounded-md bg-teal-500/20 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-[#5EEAD4]">
                  {summary.unit_label}
                </span>
                {summary.top_decile_deficit && (
                  <span className="rounded-md bg-rose-500/20 border border-rose-400/40 px-2 py-0.5 text-[10px] font-semibold text-rose-300">
                    High deficit
                  </span>
                )}
              </div>
              <div className="mt-1.5 flex items-center gap-1.5">
                <MapPin className="h-4 w-4 text-[#2DD4BF] shrink-0" />
                <h2 className="text-lg font-extrabold tracking-tight text-[#F5F2EB] leading-snug truncate">
                  {summary.name}
                </h2>
              </div>
              {summary.level === "district" && summary.state_name && (
                <p className="text-xs font-medium text-[#D8D3DE] mt-0.5 pl-5">{summary.state_name}</p>
              )}
            </div>
            <div className="flex items-center gap-1 shrink-0">
              {pinned && (
                <button
                  type="button"
                  onClick={onUnpin}
                  title="Unpin selection (Esc)"
                  aria-label="Unpin region"
                  className="rounded-lg p-1.5 text-[#5EEAD4] hover:bg-white/10 transition-colors"
                >
                  <PinOff className="h-3.5 w-3.5" />
                </button>
              )}
              <button
                type="button"
                onClick={onClose}
                title="Close sidebar"
                aria-label="Close right sidebar"
                className="rounded-lg p-1.5 text-[#C4BDCA] hover:text-[#F5F2EB] hover:bg-white/10 transition-colors"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>

          {/* Key Snapshot Row */}
          <div className="grid grid-cols-2 gap-2.5">
            <div className="rounded-xl bg-[#16141A]/85 border border-white/10 p-3">
              <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[#C4BDCA]">
                <span>Active EVs</span>
                <MetricInfoButton
                  align="left"
                  spec={{
                    title: "Active EV Fleet",
                    summary: "Total active electric vehicles in this administrative unit.",
                    formula: summary.is_forecast
                      ? "Stock(t) = Present Stock × Growth Multiplier(t)"
                      : "Stock = Registered VAHAN Active EV Count",
                  }}
                />
              </div>
              <div className="text-xl font-bold text-[#F5F2EB] tabular-nums mt-1">
                {fmtCompact(summary.evs)}
              </div>
            </div>
            <div className="rounded-xl bg-[#16141A]/85 border border-white/10 p-3">
              <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[#C4BDCA]">
                <span>Disparity</span>
                <MetricInfoButton
                  align="left"
                  spec={{
                    title: "Composite Disparity Index",
                    summary: "Combined capacity, spatial coverage, and accessibility gap score.",
                    formula: "0.55 × Capacity + 0.25 × Coverage + 0.20 × Accessibility",
                    liveBreakdown: `Composite score: ${summary.gap_pct.toFixed(1)}%`,
                  }}
                />
              </div>
              <div
                className={`text-xl font-extrabold tabular-nums mt-1 ${
                  summary.gap_pct >= 65
                    ? "text-[#FB7185]"
                    : summary.gap_pct >= 40
                      ? "text-[#FBBF24]"
                      : "text-[#5EEAD4]"
                }`}
              >
                {summary.gap_pct.toFixed(1)}%
              </div>
            </div>
          </div>

          {/* Supply vs Demand Bar */}
          <div className="rounded-xl bg-[#16141A]/85 border border-white/10 p-3">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[#C4BDCA] mb-2">
              <span>Supply vs Demand</span>
              <MetricInfoButton
                align="left"
                spec={{
                  title: "Effective Supply vs Public Demand",
                  summary:
                    "Compares modeled usable charger output against daily public EV charging energy required.",
                  formula: "Coverage Ratio = Effective Supply (kWh/d) / Public Demand (kWh/d)",
                  liveBreakdown: `${supDemRatio.toFixed(1)}% of daily demand covered`,
                }}
              />
            </div>
            <div className="h-2.5 w-full rounded-full bg-rose-500/20 overflow-hidden">
              <div
                className="h-full rounded-full bg-gradient-to-r from-teal-400 to-emerald-400 transition-all duration-500"
                style={{ width: `${Math.max(3, supDemRatio)}%` }}
              />
            </div>
            <div className="mt-2 flex items-center justify-between text-xs tabular-nums">
              <span className="text-[#5EEAD4] font-semibold">{fmtEnergy(summary.effective_supply_kwh_day)}</span>
              <span className="text-[#D8D3DE]">of {fmtEnergy(summary.demand_kwh_day)}</span>
            </div>
          </div>

          {/* Chargers by Type */}
          <div className="rounded-xl bg-[#16141A]/85 border border-white/10 p-3">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[#C4BDCA] mb-2">
              <span className="flex items-center gap-1.5">
                <Zap className="h-3.5 w-3.5 text-[#2DD4BF]" />
                <span>Chargers ({summary.existing_chargers.toLocaleString("en-IN")})</span>
              </span>
              <MetricInfoButton
                align="left"
                spec={{
                  title: "Charger Hardware Classification",
                  summary:
                    "Stations grouped by connector rating per connector: AC Slow (≤11 kW), AC Fast (12–43 kW), DC Fast (44–119 kW), DC Ultra (≥120 kW).",
                  formula: "Station Count = Sum across verified public CPO & OSM sites",
                }}
              />
            </div>
            <div className="grid grid-cols-5 gap-1.5 text-center tabular-nums">
              {[
                { label: "AC Slow", v: summary.chargers_by_type.ac_slow, cls: "text-[#7CE8FF]" },
                { label: "AC Fast", v: summary.chargers_by_type.ac_fast, cls: "text-[#5EEAD4]" },
                { label: "DC Fast", v: summary.chargers_by_type.dc_fast, cls: "text-[#FDE68A]" },
                { label: "DC Ultra", v: summary.chargers_by_type.dc_ultra, cls: "text-[#FDA4AF]" },
                { label: "Other", v: summary.chargers_by_type.other, cls: "text-slate-200" },
              ].map((c) => (
                <div key={c.label} className="rounded-lg bg-white/[0.06] px-1 py-1.5">
                  <div className={`text-xs font-bold ${c.cls}`}>{c.v}</div>
                  <div className="text-[9.5px] font-medium text-[#D8D3DE] truncate">{c.label}</div>
                </div>
              ))}
            </div>
          </div>

          {/* Disparity Breakdown */}
          <div className="rounded-xl bg-[#16141A]/85 border border-white/10 p-3 space-y-2.5">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[#C4BDCA]">
              <span>Disparity Breakdown</span>
              <MetricInfoButton
                align="left"
                spec={{
                  title: "Disparity Index Formula",
                  summary:
                    "Weighted average of three physical shortage dimensions scaled from 0% to 100%.",
                  formula: "0.55 × Capacity Deficit + 0.25 × Coverage Gap + 0.20 × Accessibility",
                  liveBreakdown: `0.55(${summary.gap_decomposition.capacity.toFixed(1)}%) + 0.25(${summary.gap_decomposition.coverage.toFixed(1)}%) + 0.20(${summary.gap_decomposition.accessibility.toFixed(1)}%) = ${summary.gap_pct.toFixed(1)}%`,
                }}
              />
            </div>
            {[
              {
                name: "Capacity Deficit",
                weight: "0.55×",
                val: summary.gap_decomposition.capacity,
                col: "bg-[#FB7185]",
                spec: {
                  title: "Capacity Deficit (55% Weight)",
                  summary: "Unmet fraction of daily EV charging demand relative to existing supply.",
                  formula: "(Demand − Effective Supply) / Demand",
                  liveBreakdown: `${summary.gap_decomposition.capacity.toFixed(1)}% unmet energy share`,
                },
              },
              {
                name: "Spatial Coverage Gap",
                weight: "0.25×",
                val: summary.gap_decomposition.coverage,
                col: "bg-[#FBBF24]",
                spec: {
                  title: "Spatial Coverage Gap (25% Weight)",
                  summary: "Share of districts or sub-regions without active public charging infrastructure.",
                  formula: "1 − (Covered Zones / Total Zones × 0.85)",
                  liveBreakdown: `${summary.gap_decomposition.coverage.toFixed(1)}% spatial blind-spot score`,
                },
              },
              {
                name: "Accessibility Friction",
                weight: "0.20×",
                val: summary.gap_decomposition.accessibility,
                col: "bg-[#38BDF8]",
                spec: {
                  title: "Accessibility Friction (20% Weight)",
                  summary: "Distance & queue friction based on stations per 10,000 EVs against readiness target.",
                  formula: "1 − min(1, Stations per 10k EVs / 120)",
                  liveBreakdown: `${summary.gap_decomposition.accessibility.toFixed(1)}% friction index`,
                },
              },
            ].map((row) => (
              <div key={row.name}>
                <div className="flex items-center justify-between text-xs text-[#F5F2EB] tabular-nums mb-1 gap-2">
                  <span className="flex items-center gap-1.5 font-medium text-[#E5E0EA] min-w-0">
                    <span className="truncate">{row.name}</span>
                    <span className="shrink-0 rounded bg-white/[0.08] px-1.5 py-0.5 text-[10px] font-medium text-[#B8B1BE]">
                      {row.weight}
                    </span>
                    <MetricInfoButton align="left" spec={row.spec} />
                  </span>
                  <span className="font-bold text-[#F5F2EB] shrink-0">{row.val.toFixed(1)}%</span>
                </div>
                <div className="h-1.5 w-full rounded-full bg-white/15 overflow-hidden">
                  <div
                    className={`h-full rounded-full ${row.col} transition-all duration-500`}
                    style={{ width: `${Math.min(100, row.val)}%` }}
                  />
                </div>
              </div>
            ))}
          </div>

          {/* Cost to Close */}
          <div className="rounded-xl bg-gradient-to-br from-teal-500/15 to-[#16141A] border border-teal-400/35 p-3">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[#C4BDCA]">
              <span>Cost to Close Gap</span>
              <MetricInfoButton
                align="left"
                spec={{
                  title: "Cost to Close Disparity Gap",
                  summary:
                    "Estimated capital expenditure for required AC 7.4 kW and DC 60 kW chargers plus 22% DISCOM feeder and civil works.",
                  formula: "CapEx = (AC × Unit Cost + DC × Unit Cost) × 1.22",
                  liveBreakdown: `${summary.cost_to_close.needed_ac_units.toLocaleString("en-IN")} AC + ${summary.cost_to_close.needed_dc_units.toLocaleString("en-IN")} DC units`,
                }}
              />
            </div>
            <div className="mt-1.5 flex items-baseline justify-between gap-2">
              <span className="text-xl font-extrabold text-[#5EEAD4] tabular-nums">
                {fmtCrore(summary.cost_to_close.total_inr_cr)}
              </span>
              <span className="text-[11px] font-medium text-[#D8D3DE] tabular-nums whitespace-nowrap">
                {summary.cost_to_close.needed_ac_units.toLocaleString("en-IN")} AC ·{" "}
                {summary.cost_to_close.needed_dc_units.toLocaleString("en-IN")} DC
              </span>
            </div>
          </div>

          {/* Clean Single-Line Model Confidence / Forecast Envelope */}
          <div className="rounded-xl bg-[#16141A]/85 border border-white/10 px-3 py-2.5 text-xs">
            <div className="flex items-center justify-between gap-2">
              <span className="flex items-center gap-1.5 font-medium text-[#E5E0EA] whitespace-nowrap">
                <TrendingUp className="h-3.5 w-3.5 text-sky-300 shrink-0" />
                <span>{hasForecastRange ? "Forecast Range" : "Forecast Confidence"}</span>
                <MetricInfoButton
                  align="left"
                  spec={{
                    title: "Historical Forecast Error Margin",
                    summary:
                      "Shows how closely past forecast models matched actual historical EV registrations (weighted Mean Absolute Percentage Error). Smaller margin means higher reliability.",
                    formula: "Error Margin = Sum(|Actual − Predicted|) / Sum(Actual)",
                    liveBreakdown: `${summary.forecast.model}: ±${summary.forecast.backtest_wmape_pct.toFixed(1)}% historical deviation`,
                  }}
                />
              </span>
              <span className="shrink-0 whitespace-nowrap rounded-md bg-white/[0.08] border border-white/15 px-2 py-0.5 text-[11px] font-semibold text-[#F5F2EB] tabular-nums">
                ±{summary.forecast.backtest_wmape_pct.toFixed(1)}% margin
              </span>
            </div>
            {hasForecastRange && (
              <div className="mt-2 pt-2 border-t border-white/15 flex items-center justify-between text-xs text-[#F5F2EB] tabular-nums">
                <span>Low {fmtCompact(summary.forecast.p10_evs)}</span>
                <span className="font-semibold text-[#5EEAD4]">Base {fmtCompact(summary.forecast.p50_evs)}</span>
                <span>High {fmtCompact(summary.forecast.p90_evs)}</span>
              </div>
            )}
          </div>

          {/* Open Planning Workspace CTA */}
          {summary.level !== "national" && (
            <button
              type="button"
              onClick={handleOpenWorkspace}
              className="mt-0.5 flex w-full items-center justify-center gap-2 rounded-xl bg-[#2DD4BF] px-3 py-2.5 text-xs font-bold text-[#16141A] hover:bg-teal-300 transition-colors shadow-lg shadow-teal-500/20"
            >
              <span>Open planning workspace</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </button>
          )}
        </>
      ) : null}
    </aside>
  );
};
