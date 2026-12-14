import React, { useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import type { UxSummary } from "../types";
import { fmtCompact, fmtEnergy, useAnimatedNumber } from "../utils";
import { ProvenanceBadge } from "./ProvenanceBadge";

interface KpiRailProps {
  summary: UxSummary | null;
  loading: boolean;
  onBreadcrumbIndia: () => void;
  onBreadcrumbState: (stateCode: string) => void;
}

const MiniTypeDonut: React.FC<{ summary: UxSummary }> = ({ summary }) => {
  const { ac_slow, ac_fast, dc_fast, dc_ultra, other } = summary.chargers_by_type;
  const total = Math.max(1, ac_slow + ac_fast + dc_fast + dc_ultra + other);
  const segs = [
    { v: ac_slow, color: "#38BDF8", label: "AC Slow" },
    { v: ac_fast, color: "#2DD4BF", label: "AC Fast" },
    { v: dc_fast, color: "#F59E0B", label: "DC Fast" },
    { v: dc_ultra, color: "#FB7185", label: "DC Ultra" },
    { v: other, color: "#94A3B8", label: "Other" },
  ];
  const r = 13;
  const circ = 2 * Math.PI * r;
  let offset = 0;

  return (
    <div className="flex items-center gap-2.5 mt-1.5">
      <svg width="36" height="36" viewBox="0 0 36 36" className="shrink-0 -rotate-90">
        <circle cx="18" cy="18" r={r} fill="none" stroke="rgba(255,255,255,0.08)" strokeWidth="4" />
        {segs.map((s) => {
          const frac = s.v / total;
          const dash = frac * circ;
          const el = (
            <circle
              key={s.label}
              cx="18"
              cy="18"
              r={r}
              fill="none"
              stroke={s.color}
              strokeWidth="4"
              strokeDasharray={`${dash} ${circ - dash}`}
              strokeDashoffset={-offset}
            />
          );
          offset += dash;
          return el;
        })}
      </svg>
      <div className="grid grid-cols-2 gap-x-2 gap-y-0.5 text-[10px] text-[#8B98A5] tabular-nums">
        <span className="flex items-center gap-1">
          <i className="h-1.5 w-1.5 rounded-full bg-sky-400" />
          AC {(ac_slow + ac_fast).toLocaleString("en-IN")}
        </span>
        <span className="flex items-center gap-1">
          <i className="h-1.5 w-1.5 rounded-full bg-amber-400" />
          DC {(dc_fast + dc_ultra).toLocaleString("en-IN")}
        </span>
      </div>
    </div>
  );
};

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
        className="pointer-events-auto ux-panel flex items-center gap-1.5 rounded-xl px-3 py-2 text-xs font-medium text-[#E6EDF3] hover:border-teal-400/40 transition-colors"
      >
        <ChevronRight className="h-4 w-4 text-[#2DD4BF]" />
        <span>KPIs</span>
      </button>
    );
  }

  return (
    <aside className="pointer-events-auto w-64 ux-panel rounded-xl p-3 flex flex-col gap-2.5 max-h-[calc(100vh-120px)] overflow-y-auto">
      {/* Header & Breadcrumb */}
      <div className="flex items-center justify-between gap-2 pb-1.5 border-b border-white/10">
        <nav aria-label="Geographic breadcrumb" className="flex flex-wrap items-center gap-1 text-[11px] font-medium">
          <button
            type="button"
            onClick={onBreadcrumbIndia}
            className={`hover:text-[#2DD4BF] transition-colors ${
              summary?.level === "national" ? "text-[#2DD4BF] font-semibold" : "text-[#8B98A5]"
            }`}
          >
            India
          </button>
          {summary && summary.level !== "national" && summary.state_code && (
            <>
              <span className="text-[#8B98A5]/50">›</span>
              <button
                type="button"
                onClick={() => onBreadcrumbState(summary.state_code!)}
                className={`hover:text-[#2DD4BF] truncate max-w-[95px] transition-colors ${
                  summary.level === "state" ? "text-[#2DD4BF] font-semibold" : "text-[#8B98A5]"
                }`}
              >
                {summary.level === "state" ? summary.name : summary.state_name ?? summary.iso_code}
              </button>
            </>
          )}
          {summary && summary.level === "district" && (
            <>
              <span className="text-[#8B98A5]/50">›</span>
              <span className="text-[#2DD4BF] font-semibold truncate max-w-[90px]">
                {summary.name}
              </span>
            </>
          )}
        </nav>
        <button
          type="button"
          onClick={() => setCollapsed(true)}
          aria-label="Collapse KPI rail"
          className="text-[#8B98A5] hover:text-[#E6EDF3]"
        >
          <ChevronLeft className="h-4 w-4" />
        </button>
      </div>

      {loading && !summary ? (
        <div className="space-y-2.5 animate-pulse">
          {[1, 2, 3, 4, 5].map((i) => (
            <div key={i} className="h-16 rounded-lg bg-white/5" />
          ))}
        </div>
      ) : summary ? (
        <div className="flex flex-col gap-2">
          {/* 1. EVs */}
          <div className="rounded-lg bg-[#0E1217]/75 border border-white/5 p-2.5">
            <div className="flex items-center justify-between text-[11px] text-[#8B98A5]">
              <span>Active EV Fleet</span>
              <ProvenanceBadge code={summary.provenance.evs} />
            </div>
            <div className="mt-1 flex items-baseline justify-between gap-2">
              <span className="text-lg font-semibold text-[#E6EDF3] tabular-nums">
                {fmtCompact(animEvs)}
              </span>
              {summary.is_forecast && (
                <span className="text-[11px] font-medium text-sky-300 tabular-nums">
                  Now {fmtCompact(summary.evs_now)} → +{summary.evs_delta_pct}%
                </span>
              )}
            </div>
          </div>

          {/* 2. Existing Chargers + Mini Donut */}
          <div className="rounded-lg bg-[#0E1217]/75 border border-white/5 p-2.5">
            <div className="flex items-center justify-between text-[11px] text-[#8B98A5]">
              <span>Existing Chargers</span>
              <ProvenanceBadge code={summary.provenance.chargers} />
            </div>
            <div className="mt-0.5 text-lg font-semibold text-[#E6EDF3] tabular-nums">
              {Math.round(animChargers).toLocaleString("en-IN")}
            </div>
            <MiniTypeDonut summary={summary} />
          </div>

          {/* 3. Effective Charging Supply Capacity (honesty label) */}
          <div className="rounded-lg bg-[#0E1217]/75 border border-white/5 p-2.5">
            <div className="flex items-center justify-between gap-1 text-[11px] text-[#8B98A5]">
              <span title="Model estimate; real delivered energy requires CPO session telemetry">
                Effective Supply Cap.
              </span>
              <ProvenanceBadge code={summary.provenance.effective_supply} />
            </div>
            <div className="mt-1 text-base font-semibold text-teal-300 tabular-nums">
              {fmtEnergy(animSupply)}
            </div>
            <div className="text-[10px] text-[#8B98A5]/80">
              Modeled effective supply capacity
            </div>
          </div>

          {/* 4. Demand */}
          <div className="rounded-lg bg-[#0E1217]/75 border border-white/5 p-2.5">
            <div className="flex items-center justify-between text-[11px] text-[#8B98A5]">
              <span>Public EV Demand</span>
              <ProvenanceBadge code={summary.provenance.demand} />
            </div>
            <div className="mt-1 flex items-baseline justify-between gap-2">
              <span className="text-base font-semibold text-[#E6EDF3] tabular-nums">
                {fmtEnergy(animDemand)}
              </span>
              {summary.is_forecast && (
                <span className="text-[10px] text-amber-300 tabular-nums">
                  Now {fmtEnergy(summary.demand_now_kwh_day)}
                </span>
              )}
            </div>
          </div>

          {/* 5. Effective Disparity Gap % */}
          <div className="rounded-lg bg-[#0E1217]/75 border border-white/5 p-2.5">
            <div className="flex items-center justify-between text-[11px] text-[#8B98A5]">
              <span>Disparity Gap (g_eff)</span>
              <ProvenanceBadge code={summary.provenance.gap} />
            </div>
            <div className="mt-1 flex items-baseline justify-between gap-2">
              <span
                className={`text-lg font-bold tabular-nums ${
                  animGap >= 65
                    ? "text-rose-400"
                    : animGap >= 40
                      ? "text-amber-300"
                      : "text-teal-300"
                }`}
              >
                {animGap.toFixed(1)}%
              </span>
              {summary.is_forecast && summary.gap_delta_pts !== 0 && (
                <span
                  className={`rounded px-1.5 py-0.5 text-[10px] font-semibold tabular-nums ${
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

          <div className="pt-1 text-[10px] text-[#8B98A5] flex items-center justify-between tabular-nums">
            <span>Data as of {summary.data_as_of} · {summary.tier}</span>
            <span>Esc: up level</span>
          </div>
        </div>
      ) : null}
    </aside>
  );
};
