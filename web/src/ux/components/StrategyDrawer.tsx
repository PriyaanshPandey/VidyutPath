import React, { useEffect, useState } from "react";
import { BookOpen, X } from "lucide-react";
import { uxApi } from "../api";
import type { ScenarioId, StrategyMetrics, SummaryLevel } from "../types";
import { fmtCompact } from "../utils";
import { MetricInfoButton } from "./MetricInfoButton";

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
    <div className="fixed inset-0 z-50 flex items-center justify-end bg-black/60 backdrop-blur-sm">
      <div className="ux-slide-right h-full w-full max-w-2xl bg-rail border-l border-ash flex flex-col divide-y divide-ash/70 overflow-y-auto shadow-2xl">
        <div className="sticky top-0 z-10 bg-rail/98 backdrop-blur-md flex items-center justify-between px-6 py-4">
          <div className="flex items-center gap-2.5">
            <BookOpen className="h-5 w-5 text-gold-text" />
            <div>
              <h2 className="text-base font-bold text-ivory">
                How We Know — {data?.entity_name ?? "Methodology & Formulas"}
              </h2>
              <p className="text-xs text-stone">
                Model pipeline, P10–P90 forecast spread, backtest accuracy & composite disparity breakdown
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close methodology drawer"
            className="rounded p-2 text-stone hover:text-ivory hover:bg-soft-charcoal"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {loading && !data ? (
          <div className="p-6 space-y-4 animate-pulse">
            <div className="h-28 bg-charcoal/60" />
            <div className="h-44 bg-charcoal/60" />
          </div>
        ) : data ? (
          <div className="divide-y divide-ash/70">
            {/* Section 1: Fleet -> Energy -> Capacity -> Gap Pipeline */}
            <section className="px-6 py-5">
              <div className="flex items-center justify-between mb-3">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-gold-text">
                  1. Fleet to Disparity Pipeline
                </h3>
                <MetricInfoButton
                  align="left"
                  spec={{
                    title: "End-to-End Calculation Pipeline",
                    summary:
                      "Traces raw vehicle stock into daily kWh demand, compares against usable charger output, and computes regional disparity.",
                    formula: "Fleet → Daily kWh Demand − Usable Supply → Composite Disparity",
                  }}
                />
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-5 divide-y sm:divide-y-0 sm:divide-x divide-ash/70 border border-ash rounded overflow-hidden bg-graphite">
                {data.pipeline.map((st, idx) => (
                  <div
                    key={st.stage}
                    className="p-3 flex flex-col justify-between"
                  >
                    <span className="text-[10px] text-stone mb-1">Step {idx + 1}</span>
                    <div className="text-xs font-medium text-ivory">{st.stage}</div>
                    <div className="mt-1.5 text-sm font-bold text-gold-text tabular-nums">
                      {st.value.toLocaleString("en-IN", { maximumFractionDigits: 1 })} {st.unit}
                    </div>
                  </div>
                ))}
              </div>
            </section>

            {/* Section 2: Forecast Fan Chart (P10-P50-P90) */}
            <section className="px-6 py-5">
              <div className="flex items-center justify-between mb-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-ivory">
                  2. EV Stock Forecast Fan Chart (P10 – P50 – P90)
                </h3>
                <MetricInfoButton
                  align="left"
                  spec={{
                    title: "Multi-Horizon Forecast Envelope",
                    summary:
                      "Shaded band shows Conservative (P10) to Optimistic (P90) monthly stock projections through 2035.",
                    formula: "Ensemble = Blend(SARIMAX, XGBoost, Ridge) calibrated via Optuna",
                  }}
                />
              </div>
              {fan.length > 1 ? (
                <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-36 overflow-visible">
                  <path d={areaPath} fill="rgba(140, 224, 122, 0.22)" stroke="none" />
                  <path d={p50Path} fill="none" stroke="rgb(var(--ux-accent-text-rgb))" strokeWidth="2.2" />
                  {fan.map((d, i) => (
                    <g key={d.year}>
                      {i % 3 === 0 || i === fan.length - 1 ? (
                        <text x={xFor(i)} y={h - 2} textAnchor="middle" fontSize="9" fill="rgb(var(--ux-muted-rgb))">
                          {d.year}
                        </text>
                      ) : null}
                    </g>
                  ))}
                  <text
                    x={xFor(fan.length - 1) - 4}
                    y={yFor(fan[fan.length - 1].p90_stock) - 4}
                    textAnchor="end"
                    fontSize="9"
                    fill="rgb(var(--ux-muted-rgb))"
                  >
                    P90: {fmtCompact(fan[fan.length - 1].p90_stock)}
                  </text>
                  <text
                    x={xFor(fan.length - 1) - 4}
                    y={yFor(fan[fan.length - 1].p50_stock) + 12}
                    textAnchor="end"
                    fontSize="9"
                    fill="rgb(var(--ux-accent-text-rgb))"
                  >
                    P50: {fmtCompact(fan[fan.length - 1].p50_stock)}
                  </text>
                </svg>
              ) : (
                <p className="text-xs text-stone">
                  Forecast fan chart is available at state and national levels.
                </p>
              )}
            </section>

            {/* Section 3: Backtest Error by Top States */}
            <section className="px-6 py-5">
              <div className="flex items-center justify-between mb-3">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-amber">
                  3. Historical Forecast Error Margin by State
                </h3>
                <MetricInfoButton
                  align="left"
                  spec={{
                    title: "Historical Forecast Error Margin",
                    summary: "Measures average deviation between past model predictions and actual historical EV registrations (lower means better accuracy).",
                    formula: "Error Margin = Sum(|Actual − Predicted|) / Sum(Actual) × 100%",
                  }}
                />
              </div>
              <div className="space-y-1.5 max-h-40 overflow-y-auto pr-1">
                {data.backtest_accuracy.map((row) => (
                  <div key={row.state} className="flex items-center gap-2 text-xs tabular-nums">
                    <span className="w-32 truncate text-ivory">{row.state}</span>
                    <div className="flex-1 h-2 rounded-full bg-charcoal overflow-hidden">
                      <div
                        className="h-full rounded-full bg-sage"
                        style={{ width: `${Math.min(100, row["backtest_wMAPE_%"] * 4)}%` }}
                      />
                    </div>
                    <span className="w-16 text-right text-stone">
                      {Number(row["backtest_wMAPE_%"]).toFixed(1)}%
                    </span>
                    <span className="w-24 truncate text-[10px] text-gold-text text-right">{row.model}</span>
                  </div>
                ))}
              </div>
            </section>

            {/* Section 4: Worked Disparity Example */}
            <section className="px-6 py-5 space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-gold-text">
                  4. Composite Disparity Index — Worked Calculation
                </h3>
                <MetricInfoButton
                  align="left"
                  spec={{
                    title: "Composite Disparity Weights",
                    summary:
                      "Balances immediate energy shortfalls (55%) with spatial coverage blind spots (25%) and access friction (20%).",
                    formula: "Index = 0.55(Capacity) + 0.25(Coverage) + 0.20(Accessibility)",
                  }}
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-ash/70 border border-ash rounded overflow-hidden bg-graphite text-xs tabular-nums">
                <div className="p-3">
                  <div className="text-[10px] text-stone">55% × Capacity Deficit</div>
                  <div className="mt-1 font-semibold text-dusty-coral">
                    {data.disparity_worked_example.g_cap_pct.toFixed(1)}%
                  </div>
                </div>
                <div className="p-3">
                  <div className="text-[10px] text-stone">25% × Coverage Gap</div>
                  <div className="mt-1 font-semibold text-muted-amber">
                    {data.disparity_worked_example.g_cov_pct.toFixed(1)}%
                  </div>
                </div>
                <div className="p-3">
                  <div className="text-[10px] text-stone">20% × Accessibility</div>
                  <div className="mt-1 font-semibold text-sage">
                    {data.disparity_worked_example.g_acc_pct.toFixed(1)}%
                  </div>
                </div>
                <div className="p-3 bg-tint-gold">
                  <div className="text-[10px] text-ivory-soft">Result ({data.entity_name})</div>
                  <div className="mt-1 text-base font-bold text-gold-text">
                    {data.disparity_worked_example.g_eff_pct.toFixed(1)}%
                  </div>
                </div>
              </div>
            </section>
          </div>
        ) : null}
      </div>
    </div>
  );
};
