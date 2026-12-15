import React from "react";
import {
  CheckCircle2,
  MapPin,
  Move,
  RotateCcw,
  Sparkles,
  X,
  Zap,
} from "lucide-react";
import type { OverrideCheckResult, RankedSiteOption, SiteStatus, TrackedSite } from "../types";
import { fmtCompact } from "../utils";
import { MetricInfoButton } from "./MetricInfoButton";

const SITE_STATUS_LIST: SiteStatus[] = [
  "Planned",
  "Site verified",
  "Under installation",
  "Completed",
];

interface SiteExplainSidebarProps {
  site: RankedSiteOption | null;
  tracked?: TrackedSite | null;
  isChecked?: boolean;
  onToggleChecked?: (siteId: string) => void;
  onStatusChange?: (siteId: string, status: SiteStatus) => Promise<void>;
  relocating?: {
    newLat: number;
    newLon: number;
    check: OverrideCheckResult | null;
    checking: boolean;
    saving: boolean;
    reasonCategory: string;
    reasonNote: string;
    onChangeReasonCategory: (v: string) => void;
    onChangeReasonNote: (v: string) => void;
    onChangeCoords: (lat: number, lon: number) => void;
    onSave: () => Promise<void>;
    onResetOriginal?: () => Promise<void>;
    onCancel: () => void;
  } | null;
  onStartRelocate?: (site: RankedSiteOption) => void;
  onResetOriginal?: (siteId: string) => Promise<void>;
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
  return (
    key
      .split(/[_\s-]+/)
      .filter(Boolean)
      .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
      .join(" ") || "Public Site"
  );
}

export const SiteExplainSidebar: React.FC<SiteExplainSidebarProps> = ({
  site,
  tracked,
  isChecked,
  onToggleChecked,
  onStatusChange,
  relocating,
  onStartRelocate,
  onResetOriginal,
  onClose,
}) => {
  if (!site) return null;

  const mixCounts = summarizeChargerMix(site.charger_mix);
  const parcelLabel = formatParcelType(site.parcel_type);
  const hasDc = mixCounts.dcFast + mixCounts.dcUltra > 0;
  const isRelocated = Boolean(site.is_relocated || tracked?.override);

  // Intuitive visual scores [15..98] aligned with realistic parcel ranges
  const popBar = Math.max(
    18,
    Math.min(98, Math.round((Math.log10(Math.max(50, site.pop_density_km2)) / 4.4) * 95)),
  );
  const trafficBar = Math.max(
    15,
    Math.min(96, Math.round((site.nearest_toll_daily_pcu / 9500) * 100)),
  );
  const gridBar =
    site.grid_dist_m <= 1000
      ? 90
      : site.grid_dist_m <= 3000
        ? 68
        : site.grid_dist_m <= 7000
          ? 45
          : 28;
  const roiBar = Math.max(
    20,
    Math.min(96, Math.round((site.efficiency_kwh_per_lakh / 10.5) * 100)),
  );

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
            {isRelocated && (
              <span className="rounded bg-tint-gold border border-champagne/55 px-1.5 py-0.5 text-[10px] font-semibold text-gold-text">
                Custom Location
              </span>
            )}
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

      {/* Inline Map Location Editor (active when user clicked "Change Location on Map") */}
      {relocating ? (
        <div className="p-4 space-y-3 text-xs">
          <div className="flex items-center justify-between">
            <span className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-gold-text">
              <Move className="h-3.5 w-3.5" />
              <span>Move Location on State Map</span>
            </span>
            <button
              type="button"
              onClick={relocating.onCancel}
              className="text-[11px] text-stone hover:text-ivory"
            >
              Cancel
            </button>
          </div>
          <p className="text-[11px] text-ivory-soft leading-relaxed">
            Click anywhere on the state map (or drag the highlighted pin) to move this charging station. Switch to{" "}
            <strong className="text-ivory">Streets</strong> on the map to align with exact roads or fuel pumps.
          </p>

          <div className="grid grid-cols-2 gap-2 tabular-nums">
            <label className="block rounded bg-graphite border border-ash px-2.5 py-1.5">
              <span className="text-[10px] text-stone">New Latitude</span>
              <input
                type="number"
                step="0.0001"
                value={relocating.newLat}
                onChange={(e) => relocating.onChangeCoords(Number(e.target.value), relocating.newLon)}
                className="mt-0.5 w-full bg-transparent text-xs font-bold text-ivory focus:outline-none"
              />
            </label>
            <label className="block rounded bg-graphite border border-ash px-2.5 py-1.5">
              <span className="text-[10px] text-stone">New Longitude</span>
              <input
                type="number"
                step="0.0001"
                value={relocating.newLon}
                onChange={(e) => relocating.onChangeCoords(relocating.newLat, Number(e.target.value))}
                className="mt-0.5 w-full bg-transparent text-xs font-bold text-ivory focus:outline-none"
              />
            </label>
          </div>

          {relocating.check && (
            <div className="rounded bg-graphite border border-ash p-2.5 space-y-2 tabular-nums">
              <div className="flex items-center justify-between">
                <span className="text-[10.5px] font-semibold text-ivory-soft">Live Location Check</span>
                {relocating.checking ? (
                  <span className="text-[10px] text-stone">Checking...</span>
                ) : (
                  <span
                    className={`rounded px-2 py-0.5 text-[10px] font-bold border ${
                      relocating.check.within_district
                        ? "bg-tint-sage border-sage/55 text-sage"
                        : "bg-tint-coral border-dusty-coral/55 text-dusty-coral"
                    }`}
                  >
                    {relocating.check.within_district ? "IN DISTRICT" : "OUTSIDE DISTRICT"}
                  </span>
                )}
              </div>
              <div className="grid grid-cols-3 divide-x divide-ash/60 border border-ash/70 rounded bg-charcoal text-center">
                <div className="p-1.5">
                  <div className="text-[9.5px] text-stone">Moved</div>
                  <div className="font-bold text-ivory">{relocating.check.shift_km} km</div>
                </div>
                <div className="p-1.5">
                  <div className="text-[9.5px] text-stone">Highway</div>
                  <div className="font-bold text-ivory">
                    {formatDistance(relocating.check.snap_to_road_m)}
                  </div>
                </div>
                <div className="p-1.5">
                  <div className="text-[9.5px] text-stone">Nearest Charger</div>
                  <div className="font-bold text-ivory">
                    {formatDistance(relocating.check.min_spacing_m)}
                  </div>
                </div>
              </div>
              <div className="flex items-center justify-between text-[11px] pt-1 border-t border-ash/70">
                <span className="text-stone">Est. Daily Yield</span>
                <span
                  className={`font-bold ${
                    relocating.check.delta_served_kwh >= 0 ? "text-sage" : "text-muted-amber"
                  }`}
                >
                  {Math.round(relocating.check.estimated_served_kwh)} kWh/d (
                  {relocating.check.delta_served_kwh >= 0 ? "+" : ""}
                  {relocating.check.delta_served_kwh})
                </span>
              </div>
            </div>
          )}

          <div>
            <label className="block text-[10.5px] font-semibold text-stone mb-1">
              Reason for Moving
            </label>
            <select
              value={relocating.reasonCategory}
              onChange={(e) => relocating.onChangeReasonCategory(e.target.value)}
              className="w-full rounded bg-graphite border border-ash px-2.5 py-1.5 text-xs text-ivory focus:border-champagne focus:outline-none"
            >
              <option value="land">Better local parcel / land availability</option>
              <option value="grid">Closer to power transformer / feeder</option>
              <option value="permission">Municipal / authority site preference</option>
              <option value="safety">Traffic / parking safety improvement</option>
              <option value="other">Other operational adjustment</option>
            </select>
          </div>

          <div>
            <label className="block text-[10.5px] font-semibold text-stone mb-1">
              Short Note
            </label>
            <input
              type="text"
              value={relocating.reasonNote}
              onChange={(e) => relocating.onChangeReasonNote(e.target.value)}
              placeholder="e.g., Shifted 400m to municipal parking lot"
              className="w-full rounded bg-graphite border border-ash px-2.5 py-1.5 text-xs text-ivory focus:border-champagne focus:outline-none"
            />
          </div>

          <div className="flex items-center gap-2 pt-1">
            <button
              type="button"
              disabled={relocating.saving || relocating.reasonNote.trim().length < 3}
              onClick={() => void relocating.onSave()}
              className="flex-1 rounded bg-champagne py-2 text-xs font-bold text-[#0E1418] hover:bg-ivory hover:text-graphite disabled:opacity-50 transition-colors"
            >
              {relocating.saving ? "Saving..." : "Save New Location"}
            </button>
            {relocating.onResetOriginal && isRelocated && (
              <button
                type="button"
                disabled={relocating.saving}
                onClick={() => void relocating.onResetOriginal?.()}
                title="Restore original model location"
                className="rounded border border-ash bg-charcoal px-3 py-2 text-xs font-medium text-ivory hover:bg-soft-charcoal transition-colors"
              >
                <RotateCcw className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        </div>
      ) : (
        <>
          {/* Section 1: Primary Snapshot */}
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

          {/* Primary Map Location & Inclusion Controls */}
          {(onStartRelocate || onToggleChecked) && (
            <div className="px-4 py-3 space-y-2">
              {onStartRelocate && (
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => onStartRelocate(site)}
                    className="flex-1 flex items-center justify-center gap-1.5 rounded border border-champagne/60 bg-tint-gold py-2 text-xs font-bold text-gold-text hover:opacity-90 transition-opacity"
                  >
                    <Move className="h-3.5 w-3.5" />
                    <span>{isRelocated ? "Adjust Location on Map" : "Change Location on Map"}</span>
                  </button>
                  {isRelocated && onResetOriginal && (
                    <button
                      type="button"
                      onClick={() => void onResetOriginal(site.site_id)}
                      title="Reset back to original location"
                      className="rounded border border-ash bg-charcoal p-2 text-ivory hover:bg-soft-charcoal transition-colors"
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              )}

              {onToggleChecked && (
                <button
                  type="button"
                  onClick={() => onToggleChecked(site.site_id)}
                  className={`w-full flex items-center justify-center gap-2 rounded py-2 text-xs font-bold transition-colors ${
                    isChecked
                      ? "bg-tint-sage border border-sage/60 text-sage hover:opacity-90"
                      : "bg-champagne text-[#0E1418] hover:bg-ivory hover:text-graphite"
                  }`}
                >
                  <CheckCircle2 className="h-4 w-4" />
                  <span>{isChecked ? "Included in Plan (Click to Remove)" : "Include Site in Plan"}</span>
                </button>
              )}
            </div>
          )}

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

            <div className="flex flex-wrap gap-1.5">
              {tags.map((tg) => (
                <span
                  key={tg.text}
                  className={`rounded border px-2 py-0.5 text-[10.5px] font-semibold ${tg.tone}`}
                >
                  {tg.text}
                </span>
              ))}
            </div>

            <p className="text-xs text-ivory-soft leading-relaxed">
              {site.is_open ? (
                <>
                  Picked as <strong className="text-ivory">#{site.state_priority_rank}</strong> in the state because this{" "}
                  <strong className="text-ivory">{parcelLabel.toLowerCase()}</strong> sits in an active{" "}
                  <strong className="text-ivory">{fmtCompact(site.pop_density_km2)}/km²</strong> neighborhood
                  {site.nearest_toll_daily_pcu > 0
                    ? ` near a route with ${site.nearest_toll_daily_pcu.toLocaleString("en-IN")} daily vehicles`
                    : ""}
                  , helping close local EV charging gaps with{" "}
                  <strong className="text-sage">+{Math.round(site.marginal_sigma_kwh)} kWh/day</strong>.
                </>
              ) : (
                <>
                  Held as a <strong className="text-ivory">reserve candidate</strong> at this{" "}
                  <strong className="text-ivory">{parcelLabel.toLowerCase()}</strong>—ready to swap into the plan if you replace another site.
                </>
              )}
            </p>

            <div className="space-y-2.5 pt-2.5 border-t border-ash/70">
              {[
                {
                  name: "Local Population",
                  valText: `${site.pop_density_km2.toLocaleString("en-IN")} / km²`,
                  pct: popBar,
                  col: "bg-champagne",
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
                  pct: gridBar,
                  col: "bg-sage",
                  spec: {
                    title: "Electrical Grid Proximity & Capacity",
                    summary:
                      "Distance to the closest mapped substation/power node and estimated spare kW headroom.",
                    formula: `${site.grid_tier > 0 ? `Grid Tier ${site.grid_tier}` : "Local Feeder"} · ${formatDistance(site.grid_dist_m)}`,
                    liveBreakdown: `${Math.round(site.spare_kw)} kW spare feeder capacity`,
                  },
                },
                {
                  name: "Value for Money",
                  valText: `${site.efficiency_kwh_per_lakh.toFixed(1)} kWh / ₹1L`,
                  pct: roiBar,
                  col: "bg-champagne",
                  spec: {
                    title: "Energy Served per ₹1 Lakh Spent",
                    summary:
                      "Measures how much daily EV charging capacity each ₹1 Lakh invested here unlocks.",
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
                    "Selected charger types match local EV mix (2W/3W vs cars) and grid capacity.",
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
                <div key={c.label} className="px-1 py-1.5">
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

          {/* Section 4: Rollout Status (visible once plan is confirmed) */}
          {tracked && (
            <div className="px-4 py-3.5 space-y-2 text-xs">
              <div className="flex items-center justify-between">
                <span className="text-stone">Rollout Status</span>
                {onStatusChange ? (
                  <select
                    value={tracked.status === "Cannot build" ? "Planned" : tracked.status}
                    onChange={(e) => void onStatusChange(tracked.site_id, e.target.value as SiteStatus)}
                    className="rounded bg-graphite border border-ash px-2 py-1 text-xs font-semibold text-gold-text focus:border-champagne focus:outline-none"
                  >
                    {SITE_STATUS_LIST.map((st) => (
                      <option key={st} value={st}>
                        {st}
                      </option>
                    ))}
                  </select>
                ) : (
                  <span className="font-semibold text-gold-text">{tracked.status}</span>
                )}
              </div>
              {tracked.override && (
                <div className="rounded bg-tint-gold border border-champagne/40 p-2 text-[11px] text-gold-text">
                  Moved ({tracked.override.reason_category}): {tracked.override.reason_note}
                </div>
              )}
            </div>
          )}
        </>
      )}
    </aside>
  );
};
