import { useEffect, useMemo, useState } from "react";
import { ArrowRight, BatteryCharging, TrendingUp } from "lucide-react";
import type { ChargerNeedResponse, ForecastOverview, ForecastStateSeries } from "../types";

interface ForecastViewProps {
  initialYear: number;
  initialPathway: "conservative" | "base" | "optimistic";
  onApplyHorizonToPlanner: (year: number, pathway: "conservative" | "base" | "optimistic") => void;
}

const YEARS = [2027, 2028, 2029, 2030, 2031, 2032, 2033, 2034, 2035];

export default function ForecastView({
  initialYear,
  initialPathway,
  onApplyHorizonToPlanner,
}: ForecastViewProps) {
  const [overview, setOverview] = useState<ForecastOverview | null>(null);
  const [selectedState, setSelectedState] = useState("All India");
  const [targetYear, setTargetYear] = useState(Math.max(2027, initialYear));
  const [pathway, setPathway] = useState<"conservative" | "base" | "optimistic">(initialPathway);
  const [ciLevel, setCiLevel] = useState<"80" | "95">("80");
  const [metric, setMetric] = useState<"stock" | "flow">("stock");
  const [series, setSeries] = useState<ForecastStateSeries | null>(null);
  const [needs, setNeeds] = useState<ChargerNeedResponse | null>(null);
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  useEffect(() => {
    fetch("/v1/forecast/overview")
      .then((r) => r.json())
      .then((d: ForecastOverview) => setOverview(d))
      .catch(() => {});
  }, []);

  useEffect(() => {
    Promise.all([
      fetch(
        `/v1/forecast/state?state=${encodeURIComponent(selectedState)}&target_year=${targetYear}&pathway=${pathway}`
      ).then((r) => r.json()),
      fetch(`/v1/forecast/charger-need?target_year=${targetYear}&pathway=${pathway}`).then((r) =>
        r.json()
      ),
    ])
      .then(([sData, nData]) => {
        setSeries(sData as ForecastStateSeries);
        setNeeds(nData as ChargerNeedResponse);
      })
      .catch(() => {});
  }, [selectedState, targetYear, pathway]);

  // Combined points for SVG time-series fan chart
  const chartModel = useMemo(() => {
    if (!series) return null;
    type Pt = {
      month: string;
      val: number;
      isFc: boolean;
      scLo: number;
      scHi: number;
      ciLo: number;
      ciHi: number;
    };
    const pts: Pt[] = [
      ...series.history.map((h) => {
        const v = metric === "stock" ? h.stock : h.flow;
        return { month: h.month, val: v, isFc: false, scLo: v, scHi: v, ciLo: v, ciHi: v };
      }),
      ...series.forecast.map((f) => {
        const val = metric === "stock" ? f.stock : f.flow;
        const scLo = metric === "stock" ? f.stock_conservative : f.flow_conservative;
        const scHi = metric === "stock" ? f.stock_optimistic : f.flow_optimistic;
        const ciLo =
          metric === "stock"
            ? ciLevel === "80"
              ? f.stock_p10
              : f.stock_p2_5
            : ciLevel === "80"
              ? f.flow_p10
              : f.flow_p2_5;
        const ciHi =
          metric === "stock"
            ? ciLevel === "80"
              ? f.stock_p90
              : f.stock_p97_5
            : ciLevel === "80"
              ? f.flow_p90
              : f.flow_p97_5;
        return { month: f.month, val, isFc: true, scLo, scHi, ciLo, ciHi };
      }),
    ];
    const maxY = Math.max(
      1,
      ...pts.map((p) => Math.max(p.val, p.scHi, p.ciHi))
    );
    return { pts, maxY, nHist: series.history.length };
  }, [series, metric, ciLevel]);

  const W = 820;
  const H = 295;
  const PAD = { l: 64, r: 22, t: 22, b: 36 };
  const plotW = W - PAD.l - PAD.r;
  const plotH = H - PAD.t - PAD.b;

  const matchingNeed = useMemo(() => {
    if (!needs) return null;
    if (selectedState === "All India") return needs.totals;
    const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, "");
    const t = norm(selectedState);
    return (
      needs.states.find((s) => norm(s.state_name) === t) ??
      needs.states.find((s) => norm(s.state_name).includes(t.slice(0, 6))) ??
      null
    );
  }, [needs, selectedState]);

  const natSum = overview?.national_summary;
  const targetDecStr = `${targetYear}-12-01`;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      {/* Top Forecast Engine Control Header */}
      <div className="card" style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", alignItems: "center", gap: 12 }}>
        <div>
          <h2 style={{ margin: 0, display: "flex", alignItems: "center", gap: 8 }}>
            <TrendingUp size={18} color="#10b981" /> India EV Growth Forecasting Engine (2014–2035)
            <span className="badge model">FCST / MODEL</span>
          </h2>
          <div style={{ fontSize: 11.5, color: "#8fa3bf", marginTop: 3 }}>
            Migrated `forecast_engine` (ETS + Prophet + Global ML Ensemble across 36 States/UTs & 725 Districts) • Standalone UI: <code>streamlit run forecast_engine/app.py</code>
          </div>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <select value={selectedState} onChange={(e) => setSelectedState(e.target.value)} style={{ width: 195 }}>
            {(overview?.states ?? ["All India"]).map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>
          <select value={targetYear} onChange={(e) => setTargetYear(Number(e.target.value))} style={{ width: 105 }}>
            {YEARS.map((y) => (
              <option key={y} value={y}>Year {y}</option>
            ))}
          </select>
          <select value={pathway} onChange={(e) => setPathway(e.target.value as "conservative" | "base" | "optimistic")} style={{ width: 135 }}>
            <option value="conservative">Conservative</option>
            <option value="base">Base Pathway</option>
            <option value="optimistic">Optimistic</option>
          </select>
          <select value={metric} onChange={(e) => setMetric(e.target.value as "stock" | "flow")} style={{ width: 145 }}>
            <option value="stock">Cumulative Stock</option>
            <option value="flow">Monthly Flow</option>
          </select>
          <select value={ciLevel} onChange={(e) => setCiLevel(e.target.value as "80" | "95")} style={{ width: 115 }}>
            <option value="80">80% Band</option>
            <option value="95">95% Band</option>
          </select>
          <button
            className="primary"
            style={{ padding: "7px 12px", fontSize: 12, display: "flex", alignItems: "center", gap: 6 }}
            onClick={() => onApplyHorizonToPlanner(targetYear, pathway)}
          >
            Plan Chargers for {targetYear} <ArrowRight size={13} />
          </button>
        </div>
      </div>

      {/* 6 Forecast KPIs */}
      {series && (
        <div className="kpi-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(175px, 1fr))" }}>
          <div className="kpi-card">
            <div className="kpi-title"><span>Forecast Stock ({targetYear}-12)</span><span className="badge model">FCST</span></div>
            <div className="kpi-value">{(series.kpis.target_stock / 1e6).toFixed(2)}M</div>
            <div className="kpi-sub">+{(series.kpis.incremental_stock / 1e6).toFixed(2)}M vs {series.kpis.last_actual_month}</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-title"><span>{targetYear} Annual Regs</span><span className="badge model">FLOW</span></div>
            <div className="kpi-value">{Math.round(series.kpis.target_annual_flow).toLocaleString()}</div>
            <div className="kpi-sub">{series.kpis.yoy_flow_pct >= 0 ? "+" : ""}{series.kpis.yoy_flow_pct.toFixed(1)}% YoY growth</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-title"><span>Stock CAGR</span></div>
            <div className="kpi-value">{series.kpis.stock_cagr_pct.toFixed(1)}%/yr</div>
            <div className="kpi-sub">India Share: {series.kpis.share_of_india_pct.toFixed(2)}%</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-title"><span>Confidence / Tier</span></div>
            <div className="kpi-value">{series.kpis.confidence} ({series.kpis.tier})</div>
            <div className="kpi-sub">{series.kpis.model} • wMAPE {series.kpis.backtest_wmape_pct.toFixed(1)}%</div>
          </div>
          {matchingNeed && (
            <>
              <div className="kpi-card" style={{ borderColor: "rgba(16,185,129,0.4)" }}>
                <div className="kpi-title"><span>Projected Demand ({targetYear})</span><span className="badge obs">NEED</span></div>
                <div className="kpi-value">{(matchingNeed.projected_demand_kwh_day / 1e6).toFixed(2)} GWh/d</div>
                <div className="kpi-sub">Deficit: {(matchingNeed.projected_deficit_kwh_day / 1e6).toFixed(2)} GWh/d over existing</div>
              </div>
              <div className="kpi-card" style={{ borderColor: "rgba(56,189,248,0.45)" }}>
                <div className="kpi-title"><span>Predicted Chargers Needed</span><span className="badge assum">PLAN</span></div>
                <div className="kpi-value">{matchingNeed.needed_total_chargers.toLocaleString()}</div>
                <div className="kpi-sub">
                  {matchingNeed.needed_ac_units.toLocaleString()} AC + {matchingNeed.needed_dc_fast_units.toLocaleString()} DC ({matchingNeed.needed_power_mw.toLocaleString()} MW)
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {/* Main Chart + Predicted Charger Need Split */}
      <div className="workspace-split" style={{ gridTemplateColumns: "1.55fr 1fr" }}>
        <div className="card">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
            <h2 style={{ margin: 0 }}>{selectedState}: Historical & Forecast {metric === "stock" ? "EV Fleet Stock" : "Monthly Flow"}</h2>
            <span style={{ fontSize: 11, color: "#94a3b8" }}>
              Hover chart to inspect exact month bounds ({ciLevel}% CI + Scenario band)
            </span>
          </div>
          {chartModel && (
            <div style={{ position: "relative" }}>
              <svg
                viewBox={`0 0 ${W} ${H}`}
                style={{ width: "100%", height: "auto", background: "#070c14", borderRadius: 10, border: "1px solid #1e2d44" }}
                onMouseLeave={() => setHoverIdx(null)}
                onMouseMove={(e) => {
                  const rect = e.currentTarget.getBoundingClientRect();
                  const relX = ((e.clientX - rect.left) / rect.width) * W;
                  const frac = Math.max(0, Math.min(1, (relX - PAD.l) / plotW));
                  setHoverIdx(Math.round(frac * (chartModel.pts.length - 1)));
                }}
              >
                {(() => {
                  const { pts, maxY, nHist } = chartModel;
                  const xAt = (i: number) => PAD.l + (i / Math.max(1, pts.length - 1)) * plotW;
                  const yAt = (v: number) => PAD.t + plotH - (Math.max(0, v) / maxY) * plotH;

                  const histPath = pts
                    .slice(0, nHist)
                    .map((p, i) => `${i === 0 ? "M" : "L"}${xAt(i).toFixed(1)},${yAt(p.val).toFixed(1)}`)
                    .join(" ");
                  const fcStart = Math.max(0, nHist - 1);
                  const fcPath = pts
                    .slice(fcStart)
                    .map((p, k) => `${k === 0 ? "M" : "L"}${xAt(fcStart + k).toFixed(1)},${yAt(p.val).toFixed(1)}`)
                    .join(" ");

                  const fcPts = pts.slice(nHist);
                  const scPoly =
                    fcPts.length > 0
                      ? [
                          ...fcPts.map((p, k) => `${xAt(nHist + k).toFixed(1)},${yAt(p.scHi).toFixed(1)}`),
                          ...fcPts
                            .slice()
                            .reverse()
                            .map((p, k) => `${xAt(pts.length - 1 - k).toFixed(1)},${yAt(p.scLo).toFixed(1)}`),
                        ].join(" ")
                      : "";
                  const ciPoly =
                    fcPts.length > 0
                      ? [
                          ...fcPts.map((p, k) => `${xAt(nHist + k).toFixed(1)},${yAt(p.ciHi).toFixed(1)}`),
                          ...fcPts
                            .slice()
                            .reverse()
                            .map((p, k) => `${xAt(pts.length - 1 - k).toFixed(1)},${yAt(p.ciLo).toFixed(1)}`),
                        ].join(" ")
                      : "";

                  const tgtIdx = pts.findIndex((p) => p.month === targetDecStr);
                  const ticks = [0, 0.25, 0.5, 0.75, 1.0];
                  const yrTicks = [2015, 2018, 2021, 2024, 2026, 2030, 2035];
                  return (
                    <>
                      {ticks.map((t) => {
                        const y = PAD.t + plotH * (1 - t);
                        const val = maxY * t;
                        const lbl = val >= 1e6 ? `${(val / 1e6).toFixed(1)}M` : val >= 1e3 ? `${(val / 1e3).toFixed(0)}k` : `${Math.round(val)}`;
                        return (
                          <g key={t}>
                            <line x1={PAD.l} x2={W - PAD.r} y1={y} y2={y} stroke="#1a273b" strokeWidth="1" />
                            <text x={PAD.l - 8} y={y + 4} fill="#8fa3bf" fontSize="10" textAnchor="end">{lbl}</text>
                          </g>
                        );
                      })}
                      {yrTicks.map((yr) => {
                        const idx = pts.findIndex((p) => p.month.startsWith(`${yr}-`));
                        if (idx < 0) return null;
                        return (
                          <text key={yr} x={xAt(idx)} y={H - 12} fill="#8fa3bf" fontSize="10" textAnchor="middle">{yr}</text>
                        );
                      })}
                      {scPoly && <polygon points={scPoly} fill="rgba(245, 158, 11, 0.16)" />}
                      {ciPoly && <polygon points={ciPoly} fill="rgba(244, 63, 94, 0.18)" />}
                      <path d={histPath} fill="none" stroke="#38bdf8" strokeWidth="2.4" />
                      <path d={fcPath} fill="none" stroke="#10b981" strokeWidth="2.4" strokeDasharray="6 4" />
                      <line x1={xAt(nHist - 1)} x2={xAt(nHist - 1)} y1={PAD.t} y2={H - PAD.b} stroke="#64748b" strokeDasharray="3 3" />
                      {tgtIdx >= 0 && (
                        <line x1={xAt(tgtIdx)} x2={xAt(tgtIdx)} y1={PAD.t} y2={H - PAD.b} stroke="#facc15" strokeDasharray="4 3" />
                      )}
                      {hoverIdx !== null && pts[hoverIdx] && (
                        <g>
                          <line x1={xAt(hoverIdx)} x2={xAt(hoverIdx)} y1={PAD.t} y2={H - PAD.b} stroke="#e2e8f0" strokeWidth="1" />
                          <circle cx={xAt(hoverIdx)} cy={yAt(pts[hoverIdx].val)} r={4.5} fill={pts[hoverIdx].isFc ? "#10b981" : "#38bdf8"} stroke="#fff" strokeWidth="1.5" />
                        </g>
                      )}
                    </>
                  );
                })()}
              </svg>
              {hoverIdx !== null && chartModel.pts[hoverIdx] && (
                <div className="mini-box" style={{ marginTop: 8, display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 10 }}>
                  <span><strong>{chartModel.pts[hoverIdx].month.slice(0, 7)}</strong> ({chartModel.pts[hoverIdx].isFc ? "Forecast" : "Actual"})</span>
                  <span style={{ color: "#34d399" }}>
                    Value: <strong>{Math.round(chartModel.pts[hoverIdx].val).toLocaleString()}</strong>
                  </span>
                  {chartModel.pts[hoverIdx].isFc && (
                    <span style={{ color: "#fbbf24" }}>
                      {ciLevel}% CI: [{Math.round(chartModel.pts[hoverIdx].ciLo).toLocaleString()} – {Math.round(chartModel.pts[hoverIdx].ciHi).toLocaleString()}]
                    </span>
                  )}
                </div>
              )}
            </div>
          )}
        </div>

        {/* All-India Charger Need Prediction Leaderboard for Target Year */}
        <div className="card" style={{ maxHeight: 420, overflowY: "auto" }}>
          <h2 style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <BatteryCharging size={16} color="#34d399" /> Predicted Charger Need ({targetYear} {pathway})
          </h2>
          <div style={{ fontSize: 11.5, color: "#94a3b8", marginBottom: 8 }}>
            Combines VAHAN fleet mix + 26,703 installed stations with `forecast_engine` state growth multipliers:
          </div>
          {needs && (
            <table>
              <thead>
                <tr>
                  <th>State / UT</th>
                  <th>Growth</th>
                  <th>Proj EVs</th>
                  <th>Deficit (MWh/d)</th>
                  <th>AC + DC Needed</th>
                </tr>
              </thead>
              <tbody>
                {needs.states.slice(0, 18).map((st) => (
                  <tr key={st.state_code}>
                    <td><strong>{st.state_name}</strong></td>
                    <td>{st.growth_multiplier.toFixed(2)}×</td>
                    <td>{(st.projected_active_evs / 1e3).toFixed(0)}k</td>
                    <td>{(st.projected_deficit_kwh_day / 1e3).toFixed(0)}</td>
                    <td style={{ color: "#34d399" }}><strong>{st.needed_total_chargers.toLocaleString()}</strong> <span style={{ color: "#8fa3bf" }}>({st.needed_dc_fast_units.toLocaleString()} DC)</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>

      {/* Bottom Row: Districts / Leaderboard / National Summary Audit */}
      <div className="workspace-split" style={{ gridTemplateColumns: "1fr 1fr" }}>
        <div className="card" style={{ maxHeight: 330, overflowY: "auto" }}>
          <h2>
            {selectedState !== "All India" && series?.districts.length
              ? `District EV Share Allocation — ${selectedState} (${targetYear})`
              : "Model Backtest Benchmark Leaderboard (All India Pooled wMAPE)"}
          </h2>
          {selectedState !== "All India" && series?.districts.length ? (
            <table>
              <thead>
                <tr><th>District</th><th>3y Share</th><th>Proj {targetYear} Stock</th><th>Proj Annual Flow</th></tr>
              </thead>
              <tbody>
                {series.districts.map((d) => (
                  <tr key={d.district}>
                    <td><strong>{d.district}</strong></td>
                    <td>{d.district_share_pct.toFixed(2)}%</td>
                    <td>{d.projected_stock.toLocaleString()}</td>
                    <td>{d.projected_annual_flow.toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            overview && (
              <table>
                <thead>
                  <tr><th>Rank</th><th>Model</th><th>Feature Set</th><th>Pooled wMAPE ↓</th><th>MASE ↓</th></tr>
                </thead>
                <tbody>
                  {overview.leaderboard.slice(0, 12).map((r, i) => (
                    <tr key={i}>
                      <td>#{String(r.Rank ?? i + 1)}</td>
                      <td><strong>{String(r.Model ?? "")}</strong></td>
                      <td>{String(r.Feature_Set ?? "")}</td>
                      <td>{Number(r["Pooled_wMAPE_%"] ?? 0).toFixed(2)}%</td>
                      <td>{Number(r.Median_MASE ?? 0).toFixed(2)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )
          )}
        </div>

        <div className="card" style={{ maxHeight: 330, overflowY: "auto" }}>
          <h2>State Accuracy & Forecast Summary ({natSum?.total_states_forecasted ?? 36} States/UTs)</h2>
          {natSum && (
            <div className="mini-box" style={{ marginBottom: 8, lineHeight: 1.5 }}>
              <div>Winner: <strong>{natSum.winning_benchmark_model}</strong> ({natSum.benchmark_pooled_wmape}% pooled wMAPE; {natSum.benchmark_allindia_wmape}% All-India)</div>
              <div style={{ color: "#fbbf24" }}>PCA Audit: {natSum.pca_verdict}</div>
              <div style={{ color: "#94a3b8" }}>{natSum.saturation_cap_note}</div>
            </div>
          )}
          {overview && (
            <table>
              <thead>
                <tr><th>State / UT</th><th>Tier</th><th>Selected Ensemble</th><th>wMAPE ↓</th></tr>
              </thead>
              <tbody>
                {overview.state_metrics.slice(0, 20).map((m, i) => (
                  <tr key={i} className="clickable" onClick={() => setSelectedState(String(m.state ?? "All India"))}>
                    <td><strong>{String(m.state ?? "")}</strong></td>
                    <td>{String(m.tier ?? "")}</td>
                    <td>{String(m.model ?? "")}</td>
                    <td>{Number(m["backtest_wMAPE_%"] ?? 0).toFixed(1)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
}
