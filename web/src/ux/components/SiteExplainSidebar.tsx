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

function formatParcelType(raw: string | null | undefined): string {
  const key = String(raw ?? "").trim().toLowerCase();
  const map: Record<string, string> = {
    fuel_pump: "Fuel Station",
    petrol_pump: "Fuel Station",
    highway_hub: "Highway Plaza",
    highway_rest: "Highway Waypoint",
    urban_hub: "City Public Hub",
    commercial: "Commercial Complex",
    transit_hub: "Transit Terminal",
    parking: "Public Parking",
    municipal: "Municipal Land",
  };
  if (map[key]) return map[key];
  return key
    .split(/[_\s-]+/)
    .filter(Boolean)
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(" ") || "Public Site";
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
  const parcelLabel = formatParcelType(site.parcel_type);
  const hasDc = mixCounts.dcFast + mixCounts.dcUltra > 0;

  // Intuitive visual scores [15..98] aligned with realistic parcel ranges
  const popBar = Math.max(18, Math.min(98, Math.round((Math.log10(Math.max(50, site.pop_density_km2)) / 4.4) * 95)));
  const trafficBar = Math.max(15, Math.min(96, Math.round((site.nearest_toll_daily_pcu / 9500) * 100)));
  const gridBar =
    site.grid_dist_m <= 1000
      ? 90
      : site.grid_dist_m <= 3000
        ? 68
        : site.grid_dist_m <= 7000
          ? 45
          : 28;
  const roiBar = Math.max(20, Math.min(96, Math.round((site.efficiency_kwh_per_lakh / 10.5) * 100)));

  // Simple rating tags that explain strength at a glance
  const tags: { text: string; tone: string }[] = [];
  if (site.pop_density_km2 >= 5000) {
    tags.push({ text: "High Population Area", tone: "bg-tint-sage text-sage border-sage/55" });
  } else if (site.pop_density_km2 >= 1000) {
    tags.push({ text: "Growing Neighborhood", tone: "bg-tint-gold text-gold-text border-champagne/55" });
  }
  if (site.nearest_toll_daily_pcu >= 3500) {
    tags.push({ text: "Busy Highway Route", tone: "bg-graphite text-ivory border-ash" });
  }
  if (site.grid_dist_m <= 1500) {
    tags.push({ text: "Near Power Line", tone: "bg-tint-sage text-sage border-sage/55" });
  } else {
    tags.push({
      text: `Power Line ${formatDistance(site.grid_dist_m)} Away`,
      tone: "bg-tint-amber text-muted-amber border-muted-amber/55",
    });
  }

  return (
    <aside className="ux-slide-right fixed top-0 right-0 bottom-0 z-40 w-[374px] max-w-[92vw] h-full bg-rail/50 backdrop-blur-lg rounded-none border-y-0 border-r-0 border-l border-ash flex flex-col divide-y divide-ash/70 overflow-y-auto shadow-2xl">
      {/* Sticky High-Contrast Header */}
      <div className="sticky top-0 z-10 px-4 pt-3.5 pb-3 bg-rail/50 backdrop-blur-lg flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="rounded bg-tint-gold border border-champagne/55 px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wider text-gold-text">
              Priority #{site.state_priority_rank}
            </span>
            <span
              className={`rounded px-1.5 py-0.5 text-[10px] font-bold border ${
                site.is_open
                  ? "bg-tint-sage border-sage/55 text-sage"
                  : "bg-tint-amber border-muted-amber/55 text-muted-amber"
              }`}
            >
              {site.is_open ? "Recommended" : "Reserve Option"}
            </span>
            <span className="rounded bg-graphite border border-ash px-1.5 py-0.5 text-[10px] font-medium text-ivory-soft">
              {parcelLabel}
            </span>
          </div>

          <div className="mt-1.5 flex items-center gap-1.5">
            <MapPin className="h-4 w-4 text-gold-text shrink-0" />
            <h2 className="text-lg font-extrabold tracking-tight text-ivory leading-snug truncate">
              {site.site_name}
            </h2>
          </div>
          <p className="text-[11px] font-medium text-stone mt-0.5 pl-5 tabular-nums">
            {site.district_name} · {site.lat.toFixed(4)}°N, {site.lon.toFixed(4)}°E
          </p>
        </div>

        <button
          type="button"
          onClick={onClose}
          title="Close details"
          aria-label="Close site sidebar"
          className="rounded p-1.5 text-stone hover:text-ivory hover:bg-soft-charcoal transition-colors shrink-0"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Section 1: Primary Snapshot (EV Demand Met | Setup Cost) */}
      <div className="grid grid-cols-2 divide-x divide-ash/70">
        <div className="px-4 py-3.5">
          <div className="flex items-center justify-between text-[10.5px] font-semibold uppercase tracking-wider text-stone">
            <span>EV Demand Met</span>
            <MetricInfoButton
              align="left"
              spec={{
                title: "Daily EV Charging Demand Served",
                summary:
                  "Estimated daily electricity delivered to local and passing EVs that currently lack nearby chargers.",
                formula: "Δσ = Served_Demand(With Site) − Served_Demand(Without Site)",
                liveBreakdown: `+${site.marginal_sigma_kwh.toFixed(1)} kWh/day incremental served energy`,
              }}
            />
          </div>
          <div className="text-xl font-extrabold text-sage tabular-nums mt-1">
            +{Math.round(site.marginal_sigma_kwh)} kWh/d
          </div>
          <div className="text-[10.5px] text-stone mt-0.5">Unmet charging served daily</div>
        </div>

        <div className="px-4 py-3.5">
          <div className="flex items-center justify-between text-[10.5px] font-semibold uppercase tracking-wider text-stone">
            <span>Setup Cost</span>
            <MetricInfoButton
              align="left"
              spec={{
                title: "Estimated Site Setup Cost",
                summary:
                  "Total capital required for charger hardware, electrical feeder connection, and basic civil installation.",
                formula: "CapEx = Charger Hardware + 22% Grid & Civil Hookup",
                liveBreakdown: `Value ratio: ${site.efficiency_kwh_per_lakh.toFixed(1)} kWh served per ₹1 Lakh`,
              }}
            />
          </div>
          <div className="text-xl font-extrabold text-gold-text tabular-nums mt-1">
            ₹{site.spend_lakh.toFixed(1)} L
          </div>
          <div className="text-[10.5px] text-stone mt-0.5">Chargers + grid hookup</div>
        </div>
      </div>

      {/* Section 2: Plain-English Explainability Summary */}
      <div className="px-4 py-3.5 space-y-3">
        <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-stone">
          <span className="flex items-center gap-1.5">
            <Sparkles className="h-3.5 w-3.5 text-gold-text" />
            <span>Why This Location Makes Sense</span>
          </span>
          <MetricInfoButton
            align="left"
            spec={{
              title: "How the Siting Engine Chooses Locations",
              summary:
                "Evaluates candidate fuel stations and public hubs across population density, highway traffic, night-time commercial activity, and power grid access—avoiding duplicate coverage near existing stations.",
              formula: "Priority Score = Unmet EV Demand Served ÷ Setup Cost",
            }}
          />
        </div>

        {/* Strength Badges */}
        <div className="flex flex-wrap gap-1.5">
          {tags.map((tg) => (
            <span
              key={tg.text}
              className={`rounded border px-2.5 py-0.5 text-[10.5px] font-semibold ${tg.tone}`}
            >
              {tg.text}
            </span>
          ))}
        </div>

        {/* Plain Human Narrative */}
        <p className="text-xs text-ivory-soft leading-relaxed">
          {site.is_open ? (
            <>
              Picked as <strong className="text-ivory">#{site.state_priority_rank}</strong> in the state because this{" "}
              <strong className="text-ivory">{parcelLabel.toLowerCase()}</strong> sits in an active{" "}
              <strong className="text-ivory">{fmtCompact(site.pop_density_km2)}/km²</strong> neighborhood
              {site.nearest_toll_daily_pcu > 0
                ? ` near a route with ${site.nearest_toll_daily_pcu.toLocaleString("en-IN")} daily vehicles`
                : ""}
              , helping close local EV charging gaps with <strong className="text-sage">+{Math.round(site.marginal_sigma_kwh)} kWh/day</strong>.
            </>
          ) : (
            <>
              Held as a <strong className="text-ivory">reserve candidate</strong> at this{" "}
              <strong className="text-ivory">{parcelLabel.toLowerCase()}</strong>—ready to activate if state funding expands or a primary site proves infeasible.
            </>
          )}
        </p>

        {/* Clean 4-Factor Breakdown with Human Names + Detailed i Explainers */}
        <div className="space-y-2.5 pt-2.5 border-t border-ash/60">
          {[
            {
              name: "Local Population",
              valText: `${site.pop_density_km2.toLocaleString("en-IN")} / km²`,
              sub: site.pop_density_km2 >= 5000 ? "Dense urban zone" : "Moderate density",
              pct: popBar,
              col: "bg-ivory-soft",
              spec: {
                title: "Neighborhood Population Density",
                summary:
                  "Higher local population drives everyday 2-wheeler, 3-wheeler, and neighborhood EV charging usage.",
                formula: "WorldPop 1 km India Raster",
                liveBreakdown: `${Math.round(site.pop_density_km2).toLocaleString("en-IN")} residents per km² · Night-lights ${site.ntl_radiance.toFixed(1)} nW`,
              },
            },
            {
              name: "Nearby Highway Traffic",
              valText: `${site.nearest_toll_daily_pcu.toLocaleString("en-IN")} veh/day`,
              sub: site.nearest_toll_daily_pcu >= 4000 ? "Steady corridor flow" : "Local feeder corridor",
              pct: trafficBar,
              col: "bg-muted-amber",
              spec: {
                title: "Daily Highway Corridor Vehicles",
                summary:
                  "Real daily vehicle volume recorded at the closest National Highway FASTag toll plaza.",
                formula: "IHMCL FASTag Daily Vehicle Count (PCU/day)",
                liveBreakdown: `${site.nearest_toll_daily_pcu.toLocaleString("en-IN")} vehicles/day near this corridor`,
              },
            },
            {
              name: "Power Grid Connection",
              valText: `${formatDistance(site.grid_dist_m)} · ${Math.round(site.spare_kw)} kW free`,
              sub: site.grid_dist_m <= 1500 ? "Easy feeder hookup" : "Requires feeder line",
              pct: gridBar,
              col: "bg-champagne",
              spec: {
                title: "Electrical Grid Proximity & Capacity",
                summary:
                  "Distance to the closest mapped substation/power node and estimated spare kW headroom without major substation upgrades.",
                formula: `${site.grid_tier > 0 ? `Grid Tier ${site.grid_tier}` : "Local Feeder"} · ${formatDistance(site.grid_dist_m)}`,
                liveBreakdown: `${Math.round(site.spare_kw)} kW spare feeder capacity`,
              },
            },
            {
              name: "Value for Money",
              valText: `${site.efficiency_kwh_per_lakh.toFixed(1)} kWh / ₹1L`,
              sub: site.efficiency_kwh_per_lakh >= 5 ? "Cost-effective return" : "Standard return",
              pct: roiBar,
              col: "bg-sage",
              spec: {
                title: "Energy Served per ₹1 Lakh Spent",
                summary:
                  "Measures how much daily EV charging capacity each ₹1 Lakh invested here unlocks compared to other sites.",
                formula: "Efficiency = Daily kWh Served ÷ Setup Cost (₹ Lakhs)",
                liveBreakdown: `+${site.marginal_sigma_kwh.toFixed(1)} kWh/d ÷ ₹${site.spend_lakh.toFixed(1)} L = ${site.efficiency_kwh_per_lakh.toFixed(1)} kWh/₹L`,
              },
            },
          ].map((row) => (
            <div key={row.name}>
              <div className="flex items-center justify-between text-xs text-ivory tabular-nums mb-1 gap-2">
                <span className="flex items-center gap-1.5 font-medium text-ivory-soft min-w-0">
                  <span className="truncate">{row.name}</span>
                  <MetricInfoButton align="left" spec={row.spec} />
                </span>
                <span className="font-semibold text-ivory shrink-0 text-[11px]">{row.valText}</span>
              </div>
              <div className="h-1.5 w-full rounded-full bg-charcoal overflow-hidden">
                <div
                  className={`h-full rounded-full ${row.col} transition-all duration-500`}
                  style={{ width: `${row.pct}%` }}
                />
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Section 3: Hardware Configuration */}
      <div className="px-4 py-3.5 space-y-2.5">
        <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-stone">
          <span className="flex items-center gap-1.5">
            <Zap className="h-3.5 w-3.5 text-gold-text" />
            <span>Chargers to Install ({site.total_units})</span>
          </span>
          <MetricInfoButton
            align="left"
            spec={{
              title: "Recommended Charger Hardware Mix",
              summary:
                "Selected charger types match both local EV mix (2W/3W vs cars) and available grid power at this parcel.",
              formula: "AC Slow (≤11 kW) · AC Fast (22 kW) · DC Fast (50–60 kW) · DC Ultra (≥120 kW)",
            }}
          />
        </div>
        <div className="grid grid-cols-5 divide-x divide-ash/70 border border-ash rounded overflow-hidden bg-graphite text-center tabular-nums">
          {[
            { label: "AC Slow", v: mixCounts.acSlow, cls: "text-ivory" },
            { label: "AC Fast", v: mixCounts.acFast, cls: "text-sage" },
            { label: "DC Fast", v: mixCounts.dcFast, cls: "text-muted-amber" },
            { label: "DC Ultra", v: mixCounts.dcUltra, cls: "text-dusty-coral" },
            { label: "Other", v: mixCounts.other, cls: "text-stone" },
          ].map((c) => (
            <div key={c.label} className="px-1 py-2">
              <div className={`text-xs font-bold ${c.cls}`}>{c.v}</div>
              <div className="text-[9.5px] font-medium text-stone truncate">{c.label}</div>
            </div>
          ))}
        </div>
        <p className="text-[11px] text-stone">
          {hasDc
            ? "Configured for rapid highway & commercial EV top-ups alongside local charging."
            : "Sized for neighborhood 2W/3W & passenger EV charging within local feeder limits."}
        </p>
      </div>

      {/* Section 4: Execution Status / Replacement Action */}
      {tracked && (
        <div className="px-4 py-3.5 space-y-2 text-xs">
          <div className="flex items-center justify-between">
            <span className="text-stone">Rollout Status</span>
            <span className="font-bold text-gold-text">{tracked.status}</span>
          </div>
          {tracked.override && (
            <div className="border-l-[3px] border-l-muted-amber bg-tint-amber px-3 py-2 text-[11px] text-muted-amber">
              Replacement logged ({tracked.override.reason_category}): Δ{tracked.override.delta_served_kwh} kWh/d at{" "}
              {tracked.override.new_lat.toFixed(4)}, {tracked.override.new_lon.toFixed(4)}
            </div>
          )}
          {tracked.status !== "Cannot build" && onReplaceSite && (
            <button
              type="button"
              onClick={() => onReplaceSite(tracked)}
              className="w-full flex items-center justify-center gap-1.5 rounded border border-dusty-coral/60 bg-tint-coral py-2 text-xs font-semibold text-dusty-coral hover:opacity-90 transition-opacity"
            >
              <ShieldAlert className="h-3.5 w-3.5" />
              <span>Site Infeasible — Pin Replacement</span>
            </button>
          )}
        </div>
      )}

      {onToggleChecked && (
        <div className="px-4 py-3.5 mt-auto">
          <button
            type="button"
            onClick={() => onToggleChecked(site.site_id)}
            className={`w-full flex items-center justify-center gap-2 rounded py-2.5 text-xs font-bold transition-colors ${
              isChecked
                ? "bg-tint-sage border border-sage/60 text-sage hover:opacity-90"
                : "bg-champagne text-[#0E1418] hover:bg-ivory hover:text-graphite"
            }`}
          >
            <CheckCircle2 className="h-4 w-4" />
            <span>{isChecked ? "Included in State Plan (Click to Exclude)" : "Include Site in State Plan"}</span>
          </button>
        </div>
      )}
    </aside>
  );
};
