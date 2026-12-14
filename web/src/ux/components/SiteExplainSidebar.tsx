import React from "react";
import { CheckCircle2, MapPin, ShieldAlert, Sparkles, X, Zap } from "lucide-react";
import type { RankedSiteOption, TrackedSite } from "../types";
import { fmtCompact } from "../utils";
import { MetricInfoButton } from "./MetricInfoButton";

interface SiteExplainSidebarProps {
  site: RankedSiteOption | null;
  tracked?: TrackedSite | null;
  isChecked?: boolean;
  onToggleChecked?: (siteId: string) => void;
  onReplaceSite?: (tracked: TrackedSite) => void;
  onClose: () => void;
}

function summarizeChargerMix(mix: Record<string, number>): {
  acSlow: number;
  acFast: number;
  dcFast: number;
  dcUltra: number;
  other: number;
} {
  let acSlow = 0;
  let acFast = 0;
  let dcFast = 0;
  let dcUltra = 0;
  let other = 0;
  for (const [k, rawV] of Object.entries(mix ?? {})) {
    const v = Number(rawV) || 0;
    const key = k.toLowerCase();
    if (key.includes("ultra") || key.includes("120") || key.includes("150") || key.includes("240")) {
      dcUltra += v;
    } else if (key.includes("dc") || key.includes("50") || key.includes("60")) {
      dcFast += v;
    } else if (key.includes("ac_fast") || key.includes("22") || key.includes("fast")) {
      acFast += v;
    } else if (key.includes("ac") || key.includes("slow") || key.includes("3") || key.includes("7")) {
      acSlow += v;
    } else {
      other += v;
    }
  }
  return { acSlow, acFast, dcFast, dcUltra, other };
}

function formatDistance(meters: number): string {
  if (!Number.isFinite(meters) || meters < 0) return "—";
  if (meters < 1000) return `${Math.round(meters)} m`;
  return `${(meters / 1000).toFixed(2)} km`;
}

export const SiteExplainSidebar: React.FC<SiteExplainSidebarProps> = ({
  site,
  tracked,
  isChecked,
  onToggleChecked,
  onReplaceSite,
  onClose,
}) => {
  if (!site) return null;

  const mixCounts = summarizeChargerMix(site.charger_mix);

  // Normalized factor scores [0..100] computed transparently from site physical telemetry
  const yieldScore = Math.min(100, Math.round((site.marginal_sigma_kwh / 600) * 100));
  const gridScore = Math.max(
    15,
    Math.min(100, Math.round(100 - Math.min(80, site.grid_dist_m / 45) + (site.spare_kw > 150 ? 10 : 0))),
  );
  const trafficScore = Math.min(100, Math.round((site.nearest_toll_daily_pcu / 18000) * 100));
  const catchmentScore = Math.min(
    100,
    Math.round((Math.log10(Math.max(10, site.pop_density_km2)) / 4.2) * 65 + Math.min(35, site.ntl_radiance * 1.4)),
  );

  // Evidence-based selection drivers derived straight from site numbers
  const drivers: string[] = [];
  if (site.is_open) {
    drivers.push(
      `Ranked #${site.state_priority_rank} statewide for marginal demand impact (+${Math.round(site.marginal_sigma_kwh)} kWh/d at ${site.efficiency_kwh_per_lakh.toFixed(1)} kWh/₹L).`,
    );
  } else {
    drivers.push(
      `Reserve candidate (${site.parcel_type}) queued below current allocation cutoff for budget expansion.`,
    );
  }
  const gridLabel = site.grid_tier > 0 ? `Tier-${site.grid_tier} feeder` : "local grid feeder";

  if (site.grid_dist_m <= 800) {
    drivers.push(
      `Strong grid feasibility: ${formatDistance(site.grid_dist_m)} to ${gridLabel} with ${Math.round(site.spare_kw)} kW headroom.`,
    );
  } else {
    drivers.push(
      `Grid hookup requires ${formatDistance(site.grid_dist_m)} extension from ${gridLabel} (${Math.round(site.spare_kw)} kW spare).`,
    );
  }
  if (site.nearest_toll_daily_pcu > 0) {
    drivers.push(
      `Captures ${fmtCompact(site.nearest_toll_daily_pcu)} daily PCU highway flow alongside ${fmtCompact(site.pop_density_km2)}/km² catchment.`,
    );
  }

  return (
    <aside className="ux-slide-right fixed top-0 right-0 bottom-0 z-40 w-[368px] max-w-[92vw] h-full ux-panel rounded-none border-y-0 border-r-0 border-l border-white/15 px-4 pb-5 pt-0 flex flex-col gap-3 overflow-y-auto shadow-2xl">
      {/* Sticky High-Contrast Header matching Control Room ContextSidebar */}
      <div className="sticky top-0 z-10 -mx-4 px-4 pt-3.5 pb-2.5 bg-[#1B1824]/95 backdrop-blur-md flex items-start justify-between gap-2 border-b border-white/15">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="rounded-md bg-teal-500/20 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-[#5EEAD4]">
              Rank #{site.state_priority_rank}
            </span>
            <span
              className={`rounded-md px-2 py-0.5 text-[10px] font-semibold border ${
                site.is_open
                  ? "bg-emerald-500/15 border-emerald-400/40 text-emerald-300"
                  : "bg-white/[0.06] border-white/15 text-[#C4BDCA]"
              }`}
            >
              {site.is_open ? "Recommended Site" : "Reserve Candidate"}
            </span>
            <span className="rounded-md bg-white/[0.06] px-2 py-0.5 text-[10px] font-medium text-[#D8D3DE]">
              {site.parcel_type}
            </span>
          </div>

          <div className="mt-1.5 flex items-center gap-1.5">
            <MapPin className="h-4 w-4 text-[#2DD4BF] shrink-0" />
            <h2 className="text-base font-extrabold tracking-tight text-[#F5F2EB] leading-snug truncate">
              {site.site_name}
            </h2>
          </div>
          <p className="text-[11px] font-medium text-[#B8B1BE] mt-0.5 pl-5 tabular-nums">
            {site.district_name} · {site.lat.toFixed(4)}, {site.lon.toFixed(4)}
          </p>
        </div>

        <button
          type="button"
          onClick={onClose}
          title="Close site explainability panel"
          aria-label="Close site sidebar"
          className="rounded-lg p-1.5 text-[#C4BDCA] hover:text-[#F5F2EB] hover:bg-white/10 transition-colors shrink-0"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Primary Snapshot: Served Energy + Site CapEx */}
      <div className="grid grid-cols-2 gap-2.5 pt-1">
        <div className="rounded-xl bg-[#16141A]/85 border border-white/10 p-3">
          <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[#C4BDCA]">
            <span>Est. Yield</span>
            <MetricInfoButton
              align="left"
              spec={{
                title: "Marginal Demand Served",
                summary:
                  "Incremental daily EV energy demand captured by deploying this site without cannibalizing adjacent stations.",
                formula: "Δσ = Served_Demand(S ∪ {site}) − Served_Demand(S)",
                liveBreakdown: `+${site.marginal_sigma_kwh.toFixed(1)} kWh/day`,
              }}
            />
          </div>
          <div className="text-xl font-extrabold text-[#5EEAD4] tabular-nums mt-1">
            +{Math.round(site.marginal_sigma_kwh)} kWh/d
          </div>
        </div>

        <div className="rounded-xl bg-[#16141A]/85 border border-teal-400/30 p-3">
          <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[#C4BDCA]">
            <span>Site CapEx</span>
            <MetricInfoButton
              align="left"
              spec={{
                title: "Site Capital Expenditure",
                summary:
                  "All-in site budget covering charger hardware units, grid transformer/feeder extension, and civil works.",
                formula: "CapEx = Σ(Unit_k × Cost_k) × (1 + Grid_Extension_Factor)",
                liveBreakdown: `Efficiency: ${site.efficiency_kwh_per_lakh.toFixed(1)} kWh served per ₹ Lakh`,
              }}
            />
          </div>
          <div className="text-xl font-extrabold text-[#F5F2EB] tabular-nums mt-1">
            ₹{site.spend_lakh.toFixed(1)} L
          </div>
        </div>
      </div>

      {/* Explainability Card: Why This Location Was Chosen */}
      <div className="rounded-xl bg-[#16141A]/85 border border-white/10 p-3 space-y-2.5">
        <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[#C4BDCA]">
          <span className="flex items-center gap-1.5">
            <Sparkles className="h-3.5 w-3.5 text-[#2DD4BF]" />
            <span>Why This Site Was Selected</span>
          </span>
          <MetricInfoButton
            align="left"
            spec={{
              title: "Site Selection Optimization",
              summary:
                "Siting engine maximizes covered EV demand under budget & grid feeder constraints, avoiding redundant clustering within coverage radii.",
              formula: "Score = Marginal Δσ / (CapEx × Grid_Penalty)",
            }}
          />
        </div>

        <ul className="space-y-1.5 text-xs text-[#E5E0EA] leading-relaxed">
          {drivers.map((txt, idx) => (
            <li key={idx} className="flex items-start gap-2">
              <span className="mt-1.5 h-1.5 w-1.5 rounded-full bg-[#2DD4BF] shrink-0" />
              <span>{txt}</span>
            </li>
          ))}
        </ul>

        {/* Factor Score Breakdown with info explainers */}
        <div className="space-y-2 pt-2 border-t border-white/10">
          {[
            {
              name: "Marginal Demand Yield",
              valText: `${site.efficiency_kwh_per_lakh.toFixed(1)} kWh/₹L`,
              pct: yieldScore,
              col: "bg-[#2DD4BF]",
              spec: {
                title: "Demand Return per ₹ Lakh",
                summary: "Measures how much unserved EV demand each ₹1 Lakh at this parcel satisfies.",
                formula: "Efficiency = Marginal kWh/day ÷ Site CapEx (₹ Lakh)",
                liveBreakdown: `+${site.marginal_sigma_kwh.toFixed(1)} kWh/d ÷ ₹${site.spend_lakh.toFixed(1)} L`,
              },
            },
            {
              name: "Grid & Feeder Readiness",
              valText: `${formatDistance(site.grid_dist_m)} · ${Math.round(site.spare_kw)} kW`,
              pct: gridScore,
              col: "bg-[#38BDF8]",
              spec: {
                title: "Electrical Grid Proximity",
                summary:
                  "Distance to nearest mapped substation/feeder line and estimated transformer spare headroom.",
                formula: `${site.grid_tier > 0 ? `Tier ${site.grid_tier}` : "Nearest"} Substation · ${formatDistance(site.grid_dist_m)}`,
                liveBreakdown: `${Math.round(site.spare_kw)} kW available feeder headroom`,
              },
            },
            {
              name: "Corridor Traffic Flow",
              valText: `${fmtCompact(site.nearest_toll_daily_pcu)} PCU/d`,
              pct: trafficScore,
              col: "bg-[#FBBF24]",
              spec: {
                title: "IHMCL FASTag Toll Corridor Traffic",
                summary:
                  "Daily Passenger Car Units passing the nearest matched national highway toll plaza.",
                formula: "Observed IHMCL FASTag Daily PCU Volume",
                liveBreakdown: `${site.nearest_toll_daily_pcu.toLocaleString("en-IN")} PCU/day`,
              },
            },
            {
              name: "Catchment & Night-Lights",
              valText: `${fmtCompact(site.pop_density_km2)}/km²`,
              pct: catchmentScore,
              col: "bg-[#A78BFA]",
              spec: {
                title: "Urban Density & Economic Activity",
                summary:
                  "Combines WorldPop 1 km population density with NOAA VIIRS 500m night-time radiance.",
                formula: `Pop ${Math.round(site.pop_density_km2)}/km² · VIIRS ${site.ntl_radiance.toFixed(1)} nW/cm²/sr`,
              },
            },
          ].map((row) => (
            <div key={row.name}>
              <div className="flex items-center justify-between text-xs text-[#F5F2EB] tabular-nums mb-1 gap-2">
                <span className="flex items-center gap-1.5 font-medium text-[#E5E0EA] min-w-0">
                  <span className="truncate">{row.name}</span>
                  <MetricInfoButton align="left" spec={row.spec} />
                </span>
                <span className="font-semibold text-[#F5F2EB] shrink-0 text-[11px]">{row.valText}</span>
              </div>
              <div className="h-1.5 w-full rounded-full bg-white/15 overflow-hidden">
                <div
                  className={`h-full rounded-full ${row.col} transition-all duration-500`}
                  style={{ width: `${Math.max(6, row.pct)}%` }}
                />
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Hardware Mix & Configuration Card */}
      <div className="rounded-xl bg-[#16141A]/85 border border-white/10 p-3">
        <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[#C4BDCA] mb-2">
          <span className="flex items-center gap-1.5">
            <Zap className="h-3.5 w-3.5 text-[#2DD4BF]" />
            <span>Planned Chargers ({site.total_units})</span>
          </span>
          <MetricInfoButton
            align="left"
            spec={{
              title: "Recommended Charger Configuration",
              summary:
                "Connector mix sized to match the parcel's feeder capacity and 2W/3W vs 4W/HD demand profile.",
              formula: "Mixed AC 7.4 kW / AC 22 kW / DC 60 kW / DC 120+ kW bays",
            }}
          />
        </div>
        <div className="grid grid-cols-5 gap-1.5 text-center tabular-nums">
          {[
            { label: "AC Slow", v: mixCounts.acSlow, cls: "text-[#7CE8FF]" },
            { label: "AC Fast", v: mixCounts.acFast, cls: "text-[#5EEAD4]" },
            { label: "DC Fast", v: mixCounts.dcFast, cls: "text-[#FDE68A]" },
            { label: "DC Ultra", v: mixCounts.dcUltra, cls: "text-[#FDA4AF]" },
            { label: "Other", v: mixCounts.other, cls: "text-slate-200" },
          ].map((c) => (
            <div key={c.label} className="rounded-lg bg-white/[0.06] px-1 py-1.5">
              <div className={`text-xs font-bold ${c.cls}`}>{c.v}</div>
              <div className="text-[9.5px] font-medium text-[#D8D3DE] truncate">{c.label}</div>
            </div>
          ))}
        </div>
      </div>

      {/* Execution Status / Replacement Action Footer */}
      {tracked && (
        <div className="rounded-xl bg-[#16141A]/85 border border-white/10 p-3 space-y-2 text-xs">
          <div className="flex items-center justify-between">
            <span className="text-[#B8B1BE]">Rollout Status</span>
            <span className="font-semibold text-[#5EEAD4]">{tracked.status}</span>
          </div>
          {tracked.override && (
            <div className="rounded-lg bg-amber-500/10 border border-amber-400/30 p-2 text-[11px] text-amber-200">
              Replacement logged ({tracked.override.reason_category}): Δ{tracked.override.delta_served_kwh} kWh/d at{" "}
              {tracked.override.new_lat.toFixed(4)}, {tracked.override.new_lon.toFixed(4)}
            </div>
          )}
          {tracked.status !== "Cannot build" && onReplaceSite && (
            <button
              type="button"
              onClick={() => onReplaceSite(tracked)}
              className="w-full flex items-center justify-center gap-1.5 rounded-xl border border-rose-400/40 bg-rose-500/15 py-2 text-xs font-semibold text-rose-200 hover:bg-rose-500/25 transition-colors"
            >
              <ShieldAlert className="h-3.5 w-3.5" />
              <span>Mark Cannot Build & Pin Replacement</span>
            </button>
          )}
        </div>
      )}

      {onToggleChecked && (
        <button
          type="button"
          onClick={() => onToggleChecked(site.site_id)}
          className={`w-full flex items-center justify-center gap-2 rounded-xl py-2.5 text-xs font-bold transition-colors ${
            isChecked
              ? "bg-emerald-500/20 border border-emerald-400/50 text-emerald-200 hover:bg-emerald-500/30"
              : "bg-[#2DD4BF] text-[#16141A] hover:bg-teal-300"
          }`}
        >
          <CheckCircle2 className="h-4 w-4" />
          <span>{isChecked ? "Included in State Plan (Click to Exclude)" : "Include Site in State Plan"}</span>
        </button>
      )}
    </aside>
  );
};
