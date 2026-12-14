import React from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, Pin, PinOff, Sparkles, X, Zap } from "lucide-react";
import type { AuthUser, UxSummary } from "../types";
import { fmtCompact, fmtCrore, fmtEnergy } from "../utils";
import { ProvenanceBadge } from "./ProvenanceBadge";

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

  return (
    <aside className="pointer-events-auto ux-slide-right w-80 sm:w-88 ux-panel rounded-xl p-4 flex flex-col gap-3 max-h-[calc(100vh-120px)] overflow-y-auto">
      {loading && !summary ? (
        <div className="space-y-3 animate-pulse">
          <div className="h-6 w-48 rounded bg-white/10" />
          <div className="h-24 rounded-lg bg-white/5" />
          <div className="h-24 rounded-lg bg-white/5" />
        </div>
      ) : summary ? (
        <>
          {/* Title Bar */}
          <div className="flex items-start justify-between gap-2 pb-2 border-b border-white/10">
            <div>
              <div className="flex items-center gap-1.5">
                <span className="text-[10px] font-semibold uppercase tracking-wider text-[#2DD4BF]">
                  {summary.unit_label}
                </span>
                {summary.top_decile_deficit && (
                  <span className="rounded bg-rose-500/20 border border-rose-400/40 px-1.5 py-0.5 text-[10px] font-semibold text-rose-300">
                    Top-decile deficit
                  </span>
                )}
              </div>
              <h2 className="text-base font-bold text-[#E6EDF3] leading-snug mt-0.5">
                {summary.name}
              </h2>
              {summary.level === "district" && summary.state_name && (
                <p className="text-[11px] text-[#8B98A5]">{summary.state_name}</p>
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
            <div className="rounded-lg bg-[#0E1217]/80 border border-white/5 p-2.5">
              <div className="flex items-center justify-between text-[10px] text-[#8B98A5]">
                <span>Active EVs</span>
                <ProvenanceBadge code={summary.provenance.evs} />
              </div>
              <div className="text-base font-semibold text-[#E6EDF3] tabular-nums mt-0.5">
                {fmtCompact(summary.evs)}
              </div>
            </div>
            <div className="rounded-lg bg-[#0E1217]/80 border border-white/5 p-2.5">
              <div className="flex items-center justify-between text-[10px] text-[#8B98A5]">
                <span>Effective Gap</span>
                <ProvenanceBadge code={summary.provenance.gap} />
              </div>
              <div
                className={`text-base font-bold tabular-nums mt-0.5 ${
                  summary.gap_pct >= 65
                    ? "text-rose-400"
                    : summary.gap_pct >= 40
                      ? "text-amber-300"
                      : "text-teal-300"
                }`}
              >
                {summary.gap_pct.toFixed(1)}%
              </div>
            </div>
          </div>

          {/* Supply vs Demand Bar */}
          <div className="rounded-lg bg-[#0E1217]/80 border border-white/5 p-3">
            <div className="flex items-center justify-between text-[11px] text-[#8B98A5] mb-1.5">
              <span>Effective Supply Cap. vs Demand</span>
              <ProvenanceBadge code={summary.provenance.effective_supply} />
            </div>
            <div className="h-2.5 w-full rounded-full bg-rose-500/20 overflow-hidden">
              <div
                className="h-full rounded-full bg-gradient-to-r from-teal-400 to-emerald-400 transition-all duration-500"
                style={{ width: `${Math.max(3, supDemRatio)}%` }}
              />
            </div>
            <div className="mt-1.5 flex items-center justify-between text-[11px] tabular-nums">
              <span className="text-teal-300">{fmtEnergy(summary.effective_supply_kwh_day)}</span>
              <span className="text-[#8B98A5]">of {fmtEnergy(summary.demand_kwh_day)}</span>
            </div>
          </div>

          {/* Chargers by Type */}
          <div className="rounded-lg bg-[#0E1217]/80 border border-white/5 p-3">
            <div className="flex items-center justify-between text-[11px] text-[#8B98A5] mb-2">
              <span className="flex items-center gap-1">
                <Zap className="h-3 w-3 text-[#2DD4BF]" />
                Chargers by Type ({summary.existing_chargers.toLocaleString("en-IN")})
              </span>
              <ProvenanceBadge code={summary.provenance.chargers} />
            </div>
            <div className="grid grid-cols-5 gap-1 text-center tabular-nums">
              {[
                { label: "AC Slow", v: summary.chargers_by_type.ac_slow, cls: "text-sky-300" },
                { label: "AC Fast", v: summary.chargers_by_type.ac_fast, cls: "text-teal-300" },
                { label: "DC Fast", v: summary.chargers_by_type.dc_fast, cls: "text-amber-300" },
                { label: "DC Ultra", v: summary.chargers_by_type.dc_ultra, cls: "text-rose-300" },
                { label: "Other", v: summary.chargers_by_type.other, cls: "text-slate-300" },
              ].map((c) => (
                <div key={c.label} className="rounded bg-white/[0.03] px-1 py-1.5">
                  <div className={`text-xs font-semibold ${c.cls}`}>{c.v}</div>
                  <div className="text-[9px] text-[#8B98A5] truncate">{c.label}</div>
                </div>
              ))}
            </div>
          </div>

          {/* Gap Decomposition (Capacity / Coverage / Accessibility) */}
          <div className="rounded-lg bg-[#0E1217]/80 border border-white/5 p-3 space-y-2">
            <div className="flex items-center justify-between text-[11px] text-[#8B98A5]">
              <span>Disparity Decomposition</span>
              <span className="text-[10px] font-mono">0.55·cap + 0.25·cov + 0.20·acc</span>
            </div>
            {[
              { name: "Capacity deficit (g_cap)", val: summary.gap_decomposition.capacity, col: "bg-rose-400" },
              { name: "Spatial coverage gap (g_cov)", val: summary.gap_decomposition.coverage, col: "bg-amber-400" },
              { name: "Accessibility friction (g_acc)", val: summary.gap_decomposition.accessibility, col: "bg-sky-400" },
            ].map((row) => (
              <div key={row.name}>
                <div className="flex justify-between text-[11px] text-[#E6EDF3] tabular-nums mb-0.5">
                  <span className="text-[#8B98A5]">{row.name}</span>
                  <span>{row.val.toFixed(1)}%</span>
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
          <div className="rounded-lg bg-gradient-to-br from-teal-500/10 to-[#0E1217] border border-teal-400/25 p-3">
            <div className="flex items-center justify-between text-[11px] text-[#8B98A5]">
              <span>Estimated Cost to Close Gap</span>
              <ProvenanceBadge code={summary.provenance.cost} />
            </div>
            <div className="mt-1 flex items-baseline justify-between">
              <span className="text-lg font-bold text-[#2DD4BF] tabular-nums">
                {fmtCrore(summary.cost_to_close.total_inr_cr)}
              </span>
              <span className="text-[11px] text-[#8B98A5] tabular-nums">
                {summary.cost_to_close.needed_ac_units.toLocaleString("en-IN")} AC ·{" "}
                {summary.cost_to_close.needed_dc_units.toLocaleString("en-IN")} DC
              </span>
            </div>
          </div>

          {/* Forecast Range P10–P90 + Backtest Error Badge */}
          <div className="rounded-lg bg-[#0E1217]/80 border border-white/5 p-3 text-[11px]">
            <div className="flex items-center justify-between text-[#8B98A5] mb-1">
              <span className="flex items-center gap-1">
                <Sparkles className="h-3 w-3 text-sky-300" />
                Forecast Envelope (P10–P90)
              </span>
              <span className="rounded bg-sky-500/15 border border-sky-400/30 px-1.5 py-0.5 text-[10px] text-sky-200 tabular-nums">
                ±{summary.forecast.backtest_wmape_pct.toFixed(1)}% wMAPE
              </span>
            </div>
            <div className="flex items-center justify-between text-[#E6EDF3] tabular-nums">
              <span>Low {fmtCompact(summary.forecast.p10_evs)}</span>
              <span className="font-semibold text-teal-300">Base {fmtCompact(summary.forecast.p50_evs)}</span>
              <span>High {fmtCompact(summary.forecast.p90_evs)}</span>
            </div>
          </div>

          {/* Open Planning Workspace CTA */}
          {summary.level !== "national" && (
            <button
              type="button"
              onClick={handleOpenWorkspace}
              className="mt-1 flex w-full items-center justify-center gap-2 rounded-lg bg-[#2DD4BF] px-3 py-2 text-xs font-semibold text-[#0E1217] hover:bg-teal-300 transition-colors shadow-lg shadow-teal-500/15"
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
