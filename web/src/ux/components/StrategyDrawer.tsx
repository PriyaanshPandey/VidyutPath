import React, { useEffect, useState } from "react";
import { BookOpen, X } from "lucide-react";
import { uxApi } from "../api";
import type { ScenarioId, StrategyMetrics, SummaryLevel } from "../types";
import { fmtCompact } from "../utils";
import { ProvenanceBadge } from "./ProvenanceBadge";

interface StrategyDrawerProps {
  open: boolean;
  onClose: () => void;
  level: SummaryLevel;
  entityId: string | null;
  scenario: ScenarioId;
}

export const StrategyDrawer: React.FC<StrategyDrawerProps> = ({
  open,
  onClose,
  level,
  entityId,
  scenario,
}) => {
  const [data, setData] = useState<StrategyMetrics | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!open) return;
    setLoading(true);
    uxApi
      .getStrategyMetrics(level, entityId, scenario)
      .then((res) => setData(res))
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [open, level, entityId, scenario]);

  if (!open) return null;

  // Fan Chart SVG coordinates
  const fan = data?.fan_chart ?? [];
  const maxStock = Math.max(1, ...fan.map((d) => d.p90_stock));
  const w = 360;
  const h = 130;
  const padX = 28;
  const padY = 14;
  const xFor = (idx: number) =>
    padX + (fan.length > 1 ? (idx / (fan.length - 1)) * (w - padX * 2) : 0);
  const yFor = (v: number) => h - padY - (v / maxStock) * (h - padY * 2);

  const areaPath =
    fan.length > 1
      ? [
          ...fan.map((d, i) => `${i === 0 ? "M" : "L"} ${xFor(i).toFixed(1)} ${yFor(d.p90_stock).toFixed(1)}`),
          ...fan
            .slice()
            .reverse()
            .map((d, ri) => {
              const i = fan.length - 1 - ri;
              return `L ${xFor(i).toFixed(1)} ${yFor(d.p10_stock).toFixed(1)}`;
            }),
          "Z",
        ].join(" ")
      : "";

  const p50Path =
    fan.length > 1
      ? fan
          .map((d, i) => `${i === 0 ? "M" : "L"} ${xFor(i).toFixed(1)} ${yFor(d.p50_stock).toFixed(1)}`)
          .join(" ")
      : "";

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-end bg-black/55 backdrop-blur-sm">
      <div className="ux-slide-right h-full w-full max-w-2xl bg-[#151B22] border-l border-white/10 p-6 overflow-y-auto shadow-2xl">
        <div className="flex items-center justify-between pb-4 border-b border-white/10">
          <div className="flex items-center gap-2.5">
            <BookOpen className="h-5 w-5 text-[#2DD4BF]" />
            <div>
              <h2 className="text-base font-bold text-[#E6EDF3]">
                How We Know — {data?.entity_name ?? "Methodology & Provenance"}
              </h2>
              <p className="text-xs text-[#8B98A5]">
                Transparent model pipeline, P10–P90 forecast spread, backtest error & disparity formula
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close methodology drawer"
            className="rounded-lg p-2 text-[#8B98A5] hover:text-[#E6EDF3] hover:bg-white/10"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {loading && !data ? (
          <div className="mt-6 space-y-4 animate-pulse">
            <div className="h-28 rounded-xl bg-white/5" />
            <div className="h-44 rounded-xl bg-white/5" />
          </div>
        ) : data ? (
          <div className="mt-5 grid grid-cols-1 gap-4">
            {/* Chart 1: Fleet -> Energy -> Capacity -> Gap Pipeline */}
            <section className="rounded-xl bg-[#0E1217] border border-white/10 p-4">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[#2DD4BF] mb-3">
                1. Fleet → Energy → Capacity → Gap Pipeline
              </h3>
              <div className="grid grid-cols-1 sm:grid-cols-5 gap-2">
                {data.pipeline.map((st, idx) => (
                  <div
                    key={st.stage}
                    className="rounded-lg bg-[#151B22] border border-white/5 p-2.5 flex flex-col justify-between"
                  >
                    <div className="flex items-center justify-between gap-1 mb-1">
                      <span className="text-[10px] text-[#8B98A5]">Step {idx + 1}</span>
                      <ProvenanceBadge code={st.provenance} />
                    </div>
                    <div className="text-xs font-medium text-[#E6EDF3]">{st.stage}</div>
                    <div className="mt-1 text-sm font-bold text-[#2DD4BF] tabular-nums">
                      {st.value.toLocaleString("en-IN", { maximumFractionDigits: 1 })} {st.unit}
                    </div>
                  </div>
                ))}
              </div>
            </section>

            {/* Chart 2: Forecast Fan Chart (P10-P50-P90) */}
            <section className="rounded-xl bg-[#0E1217] border border-white/10 p-4">
              <div className="flex items-center justify-between mb-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-sky-300">
                  2. EV Stock Forecast Fan Chart (P10 – P50 – P90)
                </h3>
                <ProvenanceBadge code="FCST" />
              </div>
              {fan.length > 1 ? (
                <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-36 overflow-visible">
                  <path d={areaPath} fill="rgba(56, 189, 248, 0.16)" stroke="none" />
                  <path d={p50Path} fill="none" stroke="#2DD4BF" strokeWidth="2.2" />
                  {fan.map((d, i) => (
                    <g key={d.year}>
                      {i % 3 === 0 || i === fan.length - 1 ? (
                        <text
                          x={xFor(i)}
                          y={h - 2}
                          textAnchor="middle"
                          fontSize="9"
                          fill="#8B98A5"
                        >
                          {d.year}
                        </text>
                      ) : null}
                    </g>
                  ))}
                  <text x={xFor(fan.length - 1) - 4} y={yFor(fan[fan.length - 1].p90_stock) - 4} textAnchor="end" fontSize="9" fill="#38BDF8">
                    P90: {fmtCompact(fan[fan.length - 1].p90_stock)}
                  </text>
                  <text x={xFor(fan.length - 1) - 4} y={yFor(fan[fan.length - 1].p50_stock) + 12} textAnchor="end" fontSize="9" fill="#2DD4BF">
                    P50: {fmtCompact(fan[fan.length - 1].p50_stock)}
                  </text>
                </svg>
              ) : (
                <p className="text-xs text-[#8B98A5]">National/State forecast fan available at state or national selection.</p>
              )}
            </section>

            {/* Chart 3: Backtest Error by Top States */}
            <section className="rounded-xl bg-[#0E1217] border border-white/10 p-4">
              <div className="flex items-center justify-between mb-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-amber-300">
                  3. Out-of-Sample Backtest Error (wMAPE %)
                </h3>
                <ProvenanceBadge code="OBS" />
              </div>
              <div className="space-y-1.5 max-h-40 overflow-y-auto pr-1">
                {data.backtest_accuracy.map((row) => (
                  <div key={row.state} className="flex items-center gap-2 text-xs tabular-nums">
                    <span className="w-32 truncate text-[#E6EDF3]">{row.state}</span>
                    <div className="flex-1 h-2 rounded-full bg-white/10 overflow-hidden">
                      <div
                        className="h-full rounded-full bg-emerald-400"
                        style={{ width: `${Math.min(100, row["backtest_wMAPE_%"] * 4)}%` }}
                      />
                    </div>
                    <span className="w-16 text-right text-[#8B98A5]">
                      {Number(row["backtest_wMAPE_%"]).toFixed(1)}%
                    </span>
                    <span className="w-24 truncate text-[10px] text-sky-300 text-right">{row.model}</span>
                  </div>
                ))}
              </div>
            </section>

            {/* Chart 4: Worked Disparity Example */}
            <section className="rounded-xl bg-[#0E1217] border border-teal-400/25 p-4">
              <div className="flex items-center justify-between mb-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-[#2DD4BF]">
                  4. Disparity Formula — Worked Example
                </h3>
                <ProvenanceBadge code="MODEL" />
              </div>
              <p className="font-mono text-xs text-[#E6EDF3] bg-[#151B22] rounded-lg px-3 py-2 border border-white/5">
                {data.disparity_worked_example.formula}
              </p>
              <p className="mt-2.5 text-xs text-[#8B98A5] tabular-nums leading-relaxed">
                For <strong className="text-[#E6EDF3]">{data.entity_name}</strong>: 0.55 ×{" "}
                <span className="text-rose-300">{data.disparity_worked_example.g_cap_pct.toFixed(1)}%</span> + 0.25 ×{" "}
                <span className="text-amber-300">{data.disparity_worked_example.g_cov_pct.toFixed(1)}%</span> + 0.20 ×{" "}
                <span className="text-sky-300">{data.disparity_worked_example.g_acc_pct.toFixed(1)}%</span> ={" "}
                <strong className="text-[#2DD4BF] text-sm">
                  {data.disparity_worked_example.g_eff_pct.toFixed(1)}%
                </strong>
              </p>
            </section>
          </div>
        ) : null}
      </div>
    </div>
  );
};
