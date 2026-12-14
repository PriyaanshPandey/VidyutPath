import React from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, Pin, PinOff, TrendingUp, X, Zap } from "lucide-react";
import type { AuthUser, UxSummary } from "../types";
import { fmtCompact, fmtCrore, fmtEnergy } from "../utils";
import { MetricInfoButton } from "./MetricInfoButton";

interface ContextSidebarProps {
  summary: UxSummary | null;
  pinned: boolean;
  loading: boolean;
  user: AuthUser | null;
  onUnpin: () => void;
  onClose: () => void;
}

export const ContextSidebar: React.FC<ContextSidebarProps> = ({
  summary,
  pinned,
  loading,
  user,
  onUnpin,
  onClose,
}) => {
  const navigate = useNavigate();

  if (!summary && !loading) return null;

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
    <aside className="pointer-events-auto ux-slide-right w-80 sm:w-88 ux-panel rounded-2xl p-4 flex flex-col gap-3 max-h-[calc(100vh-144px)] overflow-y-auto">
      {loading && !summary ? (
        <div className="space-y-3 animate-pulse">
          <div className="h-6 w-48 rounded bg-white/10" />
          <div className="h-24 rounded-xl bg-white/5" />
          <div className="h-24 rounded-xl bg-white/5" />
        </div>
      ) : summary ? (
        <>
          {/* Title Bar */}
          <div className="flex items-start justify-between gap-2 pb-2.5 border-b border-white/10">
            <div>
              <div className="flex items-center gap-1.5">
                <span className="rounded bg-teal-500/15 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-[#2DD4BF]">
                  {summary.unit_label}
                </span>
                {summary.top_decile_deficit && (
                  <span className="rounded bg-rose-500/20 border border-rose-400/40 px-1.5 py-0.5 text-[10px] font-semibold text-rose-300">
                    High deficit
                  </span>
                )}
              </div>
              <h2 className="text-lg font-extrabold tracking-tight text-[#F5F2EB] leading-snug mt-1">
                {summary.name}
              </h2>
              {summary.level === "district" && summary.state_name && (
                <p className="text-xs font-medium text-[#A69FA8]">{summary.state_name}</p>
              )}
            </div>
            <div className="flex items-center gap-1">
              {pinned && (
                <button
                  type="button"
                  onClick={onUnpin}
                  title="Unpin selection (Esc)"
                  className="rounded-lg p-1.5 text-[#2DD4BF] hover:bg-white/10 transition-colors"
                >
                  <Pin className="h-3.5 w-3.5" />
                </button>
              )}
              <button
                type="button"
                onClick={onClose}
                aria-label="Close sidebar"
                className="rounded-lg p-1.5 text-[#8B98A5] hover:text-[#E6EDF3] hover:bg-white/10 transition-colors"
              >
                {pinned ? <PinOff className="h-3.5 w-3.5" /> : <X className="h-3.5 w-3.5" />}
              </button>
            </div>
          </div>

          {/* Key Snapshot Row */}
          <div className="grid grid-cols-2 gap-2">
            <div className="rounded-xl bg-[#16141A]/80 border border-white/[0.08] p-2.5">
              <div className="flex items-center justify-between text-[10.5px] font-semibold uppercase tracking-wider text-[#A69FA8]">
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
              <div className="text-lg font-bold text-[#F5F2EB] tabular-nums mt-1">
                {fmtCompact(summary.evs)}
              </div>
            </div>
            <div className="rounded-xl bg-[#16141A]/80 border border-white/[0.08] p-2.5">
              <div className="flex items-center justify-between text-[10.5px] font-semibold uppercase tracking-wider text-[#A69FA8]">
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
                className={`text-lg font-bold tabular-nums mt-1 ${
                  summary.gap_pct >= 65
                    ? "text-[#F43F5E]"
                    : summary.gap_pct >= 40
                      ? "text-[#F59E0B]"
                      : "text-[#5EEAD4]"
                }`}
              >
                {summary.gap_pct.toFixed(1)}%
              </div>
            </div>
          </div>

          {/* Supply vs Demand Bar */}
          <div className="rounded-xl bg-[#16141A]/80 border border-white/[0.08] p-3">
            <div className="flex items-center justify-between text-[11px] text-[#A69FA8] mb-1.5">
              <span>Effective Supply vs Demand</span>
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
            <div className="mt-1.5 flex items-center justify-between text-[11px] tabular-nums">
              <span className="text-[#5EEAD4] font-medium">{fmtEnergy(summary.effective_supply_kwh_day)}</span>
              <span className="text-[#A69FA8]">of {fmtEnergy(summary.demand_kwh_day)}</span>
            </div>
          </div>

          {/* Chargers by Type */}
          <div className="rounded-xl bg-[#16141A]/80 border border-white/[0.08] p-3">
            <div className="flex items-center justify-between text-[11px] text-[#A69FA8] mb-2">
              <span className="flex items-center gap-1">
                <Zap className="h-3 w-3 text-[#2DD4BF]" />
                Chargers by Type ({summary.existing_chargers.toLocaleString("en-IN")})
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
            <div className="grid grid-cols-5 gap-1 text-center tabular-nums">
              {[
                { label: "AC Slow", v: summary.chargers_by_type.ac_slow, cls: "text-[#7CE8FF]" },
                { label: "AC Fast", v: summary.chargers_by_type.ac_fast, cls: "text-[#5EEAD4]" },
                { label: "DC Fast", v: summary.chargers_by_type.dc_fast, cls: "text-[#FDE68A]" },
                { label: "DC Ultra", v: summary.chargers_by_type.dc_ultra, cls: "text-[#FDA4AF]" },
                { label: "Other", v: summary.chargers_by_type.other, cls: "text-slate-300" },
              ].map((c) => (
                <div key={c.label} className="rounded-lg bg-white/[0.04] px-1 py-1.5">
                  <div className={`text-xs font-semibold ${c.cls}`}>{c.v}</div>
                  <div className="text-[9px] text-[#A69FA8] truncate">{c.label}</div>
                </div>
              ))}
            </div>
          </div>

          {/* Disparity Breakdown */}
          <div className="rounded-xl bg-[#16141A]/80 border border-white/[0.08] p-3 space-y-2.5">
            <div className="flex items-center justify-between text-[11px] text-[#A69FA8]">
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
                weight: "55% wt",
                val: summary.gap_decomposition.capacity,
                col: "bg-rose-400",
                spec: {
                  title: "Capacity Deficit (55% Weight)",
                  summary: "Unmet fraction of daily EV charging demand relative to existing supply.",
                  formula: "(Demand − Effective Supply) / Demand",
                  liveBreakdown: `${summary.gap_decomposition.capacity.toFixed(1)}% unmet energy share`,
                },
              },
              {
                name: "Spatial Coverage Gap",
                weight: "25% wt",
                val: summary.gap_decomposition.coverage,
                col: "bg-amber-400",
                spec: {
                  title: "Spatial Coverage Gap (25% Weight)",
                  summary: "Share of districts or sub-regions without active public charging infrastructure.",
                  formula: "1 − (Covered Zones / Total Zones × 0.85)",
                  liveBreakdown: `${summary.gap_decomposition.coverage.toFixed(1)}% spatial blind-spot score`,
                },
              },
              {
                name: "Accessibility Friction",
                weight: "20% wt",
                val: summary.gap_decomposition.accessibility,
                col: "bg-sky-400",
                spec: {
                  title: "Accessibility Friction (20% Weight)",
                  summary: "Distance & queue friction based on stations per 10,000 EVs against readiness target.",
                  formula: "1 − min(1, Stations per 10k EVs / 120)",
                  liveBreakdown: `${summary.gap_decomposition.accessibility.toFixed(1)}% friction index`,
                },
              },
            ].map((row) => (
              <div key={row.name}>
                <div className="flex items-center justify-between text-[11px] text-[#E6EDF3] tabular-nums mb-1">
                  <span className="flex items-center gap-1.5 text-[#8B98A5]">
                    <span>{row.name}</span>
                    <MetricInfoButton align="left" spec={row.spec} />
                  </span>
                  <span className="font-medium">
                    <span className="text-[10px] text-[#8B98A5] mr-1.5">{row.weight}</span>
                    {row.val.toFixed(1)}%
                  </span>
                </div>
                <div className="h-1.5 w-full rounded-full bg-white/10 overflow-hidden">
                  <div
                    className={`h-full rounded-full ${row.col} transition-all duration-500`}
                    style={{ width: `${Math.min(100, row.val)}%` }}
                  />
                </div>
              </div>
            ))}
          </div>

          {/* Cost to Close */}
          <div className="rounded-xl bg-gradient-to-br from-teal-500/12 to-[#16141A] border border-teal-400/25 p-3">
            <div className="flex items-center justify-between text-[11px] text-[#A69FA8]">
              <span>Estimated Cost to Close Gap</span>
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
            <div className="mt-1 flex items-baseline justify-between">
              <span className="text-lg font-bold text-[#2DD4BF] tabular-nums">
                {fmtCrore(summary.cost_to_close.total_inr_cr)}
              </span>
              <span className="text-[11px] text-[#A69FA8] tabular-nums">
                {summary.cost_to_close.needed_ac_units.toLocaleString("en-IN")} AC ·{" "}
                {summary.cost_to_close.needed_dc_units.toLocaleString("en-IN")} DC
              </span>
            </div>
          </div>

          {/* Clean Single-Line Model Confidence / Forecast Envelope */}
          <div className="rounded-xl bg-[#16141A]/80 border border-white/[0.08] px-3 py-2.5 text-[11px]">
            <div className="flex items-center justify-between gap-2">
              <span className="flex items-center gap-1.5 text-[#A69FA8] whitespace-nowrap">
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
              <span className="whitespace-nowrap rounded-md bg-white/[0.06] border border-white/10 px-2 py-0.5 text-[10.5px] font-medium text-[#D8D3DE] tabular-nums">
                ±{summary.forecast.backtest_wmape_pct.toFixed(1)}% error margin
              </span>
            </div>
            {hasForecastRange && (
              <div className="mt-2 pt-2 border-t border-white/10 flex items-center justify-between text-[#F5F2EB] tabular-nums">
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
              className="mt-0.5 flex w-full items-center justify-center gap-2 rounded-xl bg-[#2DD4BF] px-3 py-2.5 text-xs font-bold text-[#16141A] hover:bg-teal-300 transition-colors shadow-lg shadow-teal-500/15"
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
