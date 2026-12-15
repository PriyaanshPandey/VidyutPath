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
    tags.push({
      text: "High Population Area",
      tone: "bg-emerald-500/15 text-emerald-300 border-emerald-400/30",
    });
  } else if (site.pop_density_km2 >= 1000) {
    tags.push({
      text: "Growing Neighborhood",
      tone: "bg-teal-500/15 text-[#5EEAD4] border-teal-400/30",
    });
  }
  if (site.nearest_toll_daily_pcu >= 3500) {
    tags.push({
      text: "Busy Highway Route",
      tone: "bg-sky-500/15 text-sky-300 border-sky-400/30",
    });
  }
  if (site.grid_dist_m <= 1500) {
    tags.push({
      text: "Near Power Line",
      tone: "bg-teal-500/15 text-[#5EEAD4] border-teal-400/30",
    });
  } else {
    tags.push({
      text: `Power Line ${formatDistance(site.grid_dist_m)} Away`,
      tone: "bg-amber-500/15 text-amber-300 border-amber-400/30",
    });
  }

  return (
    <aside className="ux-slide-right fixed top-0 right-0 bottom-0 z-40 w-[374px] max-w-[92vw] h-full ux-panel rounded-none border-y-0 border-r-0 border-l border-white/15 px-4 pb-5 pt-0 flex flex-col gap-3 overflow-y-auto shadow-2xl">
      {/* Sticky Header */}
      <div className="sticky top-0 z-10 -mx-4 px-4 pt-3.5 pb-2.5 bg-[#1B1824]/95 backdrop-blur-md flex items-start justify-between gap-2 border-b border-white/15">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="rounded-md bg-teal-500/20 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-[#5EEAD4]">
              Priority #{site.state_priority_rank}
            </span>
            <span
              className={`rounded-md px-2 py-0.5 text-[10px] font-semibold border ${
                site.is_open
                  ? "bg-emerald-500/15 border-emerald-400/40 text-emerald-300"
                  : "bg-amber-500/15 border-amber-400/35 text-amber-200"
              }`}
            >
              {site.is_open ? "Recommended" : "Reserve Option"}
            </span>
            {isRelocated && (
              <span className="rounded-md bg-cyan-500/20 border border-cyan-400/40 px-2 py-0.5 text-[10px] font-semibold text-cyan-200">
                Custom Location
              </span>
            )}
            <span className="rounded-md bg-white/[0.08] px-2 py-0.5 text-[10px] font-medium text-[#E5E0EA]">
              {parcelLabel}
            </span>
          </div>

          <div className="mt-1.5 flex items-center gap-1.5">
            <MapPin className="h-4 w-4 text-[#2DD4BF] shrink-0" />
            <h2 className="text-lg font-extrabold tracking-tight text-[#F5F2EB] leading-snug truncate">
              {site.site_name}
            </h2>
          </div>
          <p className="text-[11px] font-medium text-[#B8B1BE] mt-0.5 pl-5 tabular-nums">
            {site.district_name} · {site.lat.toFixed(4)}°N, {site.lon.toFixed(4)}°E
          </p>
        </div>

        <button
          type="button"
          onClick={onClose}
          title="Close details"
          aria-label="Close site sidebar"
          className="rounded-lg p-1.5 text-[#C4BDCA] hover:text-[#F5F2EB] hover:bg-white/10 transition-colors shrink-0"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Inline Map Location Editor (active when user clicked "Change Location on Map") */}
      {relocating ? (
        <div className="rounded-xl bg-[#16141A]/95 border border-teal-400/50 p-3.5 space-y-3 text-xs">
          <div className="flex items-center justify-between">
            <span className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-[#5EEAD4]">
              <Move className="h-3.5 w-3.5" />
              <span>Move Location on State Map</span>
            </span>
            <button
              type="button"
              onClick={relocating.onCancel}
              className="text-[11px] text-[#B8B1BE] hover:text-white"
            >
              Cancel
            </button>
          </div>
          <p className="text-[11px] text-[#D8D3DE] leading-relaxed">
            Click anywhere on the state map (or drag the teal pin) to move this charging station. Switch to{" "}
            <strong className="text-white">Streets</strong> on the map to align with exact roads or fuel pumps.
          </p>

          <div className="grid grid-cols-2 gap-2 tabular-nums">
            <label className="block rounded-lg bg-[#0E1217] border border-white/10 px-2.5 py-1.5">
              <span className="text-[10px] text-[#8B98A5]">New Latitude</span>
              <input
                type="number"
                step="0.0001"
                value={relocating.newLat}
                onChange={(e) => relocating.onChangeCoords(Number(e.target.value), relocating.newLon)}
                className="mt-0.5 w-full bg-transparent text-xs font-bold text-[#F5F2EB] focus:outline-none"
              />
            </label>
            <label className="block rounded-lg bg-[#0E1217] border border-white/10 px-2.5 py-1.5">
              <span className="text-[10px] text-[#8B98A5]">New Longitude</span>
              <input
                type="number"
                step="0.0001"
                value={relocating.newLon}
                onChange={(e) => relocating.onChangeCoords(relocating.newLat, Number(e.target.value))}
                className="mt-0.5 w-full bg-transparent text-xs font-bold text-[#F5F2EB] focus:outline-none"
              />
            </label>
          </div>

          {relocating.check && (
            <div className="rounded-lg bg-[#0E1217] border border-white/10 p-2.5 space-y-2 tabular-nums">
              <div className="flex items-center justify-between">
                <span className="text-[10.5px] font-semibold text-[#C4BDCA]">Live Location Check</span>
                {relocating.checking ? (
                  <span className="text-[10px] text-[#8B98A5]">Checking...</span>
                ) : (
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                      relocating.check.within_district
                        ? "bg-emerald-500/20 text-emerald-300"
                        : "bg-rose-500/20 text-rose-300"
                    }`}
                  >
                    {relocating.check.within_district ? "IN DISTRICT" : "OUTSIDE DISTRICT"}
                  </span>
                )}
              </div>
              <div className="grid grid-cols-3 gap-1.5 text-center">
                <div className="rounded bg-white/[0.04] p-1.5">
                  <div className="text-[9.5px] text-[#8B98A5]">Moved</div>
                  <div className="font-bold text-[#F5F2EB]">{relocating.check.shift_km} km</div>
                </div>
                <div className="rounded bg-white/[0.04] p-1.5">
                  <div className="text-[9.5px] text-[#8B98A5]">Highway</div>
                  <div className="font-bold text-[#F5F2EB]">
                    {formatDistance(relocating.check.snap_to_road_m)}
                  </div>
                </div>
                <div className="rounded bg-white/[0.04] p-1.5">
                  <div className="text-[9.5px] text-[#8B98A5]">Nearest Charger</div>
                  <div className="font-bold text-[#F5F2EB]">
                    {formatDistance(relocating.check.min_spacing_m)}
                  </div>
                </div>
              </div>
              <div className="flex items-center justify-between text-[11px] pt-1 border-t border-white/10">
                <span className="text-[#8B98A5]">Est. Daily Yield</span>
                <span
                  className={`font-bold ${
                    relocating.check.delta_served_kwh >= 0 ? "text-[#5EEAD4]" : "text-amber-300"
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
            <label className="block text-[10.5px] font-semibold text-[#C4BDCA] mb-1">
              Reason for Moving
            </label>
            <select
              value={relocating.reasonCategory}
              onChange={(e) => relocating.onChangeReasonCategory(e.target.value)}
              className="w-full rounded-lg bg-[#0E1217] border border-white/15 px-2.5 py-1.5 text-xs text-[#F5F2EB]"
            >
              <option value="land">Better local parcel / land availability</option>
              <option value="grid">Closer to power transformer / feeder</option>
              <option value="permission">Municipal / authority site preference</option>
              <option value="safety">Traffic / parking safety improvement</option>
              <option value="other">Other operational adjustment</option>
            </select>
          </div>

          <div>
            <label className="block text-[10.5px] font-semibold text-[#C4BDCA] mb-1">
              Short Note
            </label>
            <input
              type="text"
              value={relocating.reasonNote}
              onChange={(e) => relocating.onChangeReasonNote(e.target.value)}
              placeholder="e.g., Shifted 400m to municipal parking lot"
              className="w-full rounded-lg bg-[#0E1217] border border-white/15 px-2.5 py-1.5 text-xs text-[#F5F2EB]"
            />
          </div>

          <div className="flex items-center gap-2 pt-1">
            <button
              type="button"
              disabled={relocating.saving || relocating.reasonNote.trim().length < 3}
              onClick={() => void relocating.onSave()}
              className="flex-1 rounded-xl bg-[#2DD4BF] py-2 text-xs font-bold text-[#16141A] hover:bg-teal-300 disabled:opacity-50"
            >
              {relocating.saving ? "Saving..." : "Save New Location"}
            </button>
            {relocating.onResetOriginal && isRelocated && (
              <button
                type="button"
                disabled={relocating.saving}
                onClick={() => void relocating.onResetOriginal?.()}
                title="Restore original model location"
                className="rounded-xl border border-white/15 px-3 py-2 text-xs font-medium text-[#D8D3DE] hover:bg-white/10"
              >
                <RotateCcw className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        </div>
      ) : (
        <>
          {/* Primary Snapshot */}
          <div className="grid grid-cols-2 gap-2.5 pt-1">
            <div className="rounded-xl bg-[#16141A]/90 border border-white/10 p-3">
              <div className="flex items-center justify-between text-[10.5px] font-semibold uppercase tracking-wider text-[#C4BDCA]">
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
              <div className="text-xl font-extrabold text-[#5EEAD4] tabular-nums mt-1">
                +{Math.round(site.marginal_sigma_kwh)} kWh/d
              </div>
              <div className="text-[10.5px] text-[#B8B1BE] mt-0.5">Unmet charging served daily</div>
            </div>

            <div className="rounded-xl bg-[#16141A]/90 border border-teal-400/30 p-3">
              <div className="flex items-center justify-between text-[10.5px] font-semibold uppercase tracking-wider text-[#C4BDCA]">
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
              <div className="text-xl font-extrabold text-[#F5F2EB] tabular-nums mt-1">
                ₹{site.spend_lakh.toFixed(1)} L
              </div>
              <div className="text-[10.5px] text-[#B8B1BE] mt-0.5">Chargers + grid hookup</div>
            </div>
          </div>

          {/* Primary Map Location & Inclusion Controls */}
          <div className="space-y-2">
            {onStartRelocate && (
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => onStartRelocate(site)}
                  className="flex-1 flex items-center justify-center gap-1.5 rounded-xl border border-teal-400/45 bg-teal-500/15 py-2 text-xs font-bold text-[#5EEAD4] hover:bg-teal-500/25 transition-colors"
                >
                  <Move className="h-3.5 w-3.5" />
                  <span>{isRelocated ? "Adjust Location on Map" : "Change Location on Map"}</span>
                </button>
                {isRelocated && onResetOriginal && (
                  <button
                    type="button"
                    onClick={() => void onResetOriginal(site.site_id)}
                    title="Reset back to original location"
                    className="rounded-xl border border-white/15 bg-white/5 p-2 text-[#D8D3DE] hover:bg-white/10"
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
                className={`w-full flex items-center justify-center gap-2 rounded-xl py-2 text-xs font-bold transition-colors ${
                  isChecked
                    ? "bg-emerald-500/20 border border-emerald-400/50 text-emerald-200 hover:bg-emerald-500/30"
                    : "bg-[#2DD4BF] text-[#16141A] hover:bg-teal-300"
                }`}
              >
                <CheckCircle2 className="h-4 w-4" />
                <span>{isChecked ? "Included in Plan (Click to Remove)" : "Include Site in Plan"}</span>
              </button>
            )}
          </div>

          {/* Plain-English Explainability Summary */}
          <div className="rounded-xl bg-[#16141A]/90 border border-white/10 p-3.5 space-y-3">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[#C4BDCA]">
              <span className="flex items-center gap-1.5">
                <Sparkles className="h-3.5 w-3.5 text-[#2DD4BF]" />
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
                  className={`rounded-full border px-2.5 py-0.5 text-[10.5px] font-semibold ${tg.tone}`}
                >
                  {tg.text}
                </span>
              ))}
            </div>

            <p className="text-xs text-[#E5E0EA] leading-relaxed">
              {site.is_open ? (
                <>
                  Picked as <strong className="text-[#F5F2EB]">#{site.state_priority_rank}</strong> in the state because this{" "}
                  <strong className="text-[#F5F2EB]">{parcelLabel.toLowerCase()}</strong> sits in an active{" "}
                  <strong className="text-[#F5F2EB]">{fmtCompact(site.pop_density_km2)}/km²</strong> neighborhood
                  {site.nearest_toll_daily_pcu > 0
                    ? ` near a route with ${site.nearest_toll_daily_pcu.toLocaleString("en-IN")} daily vehicles`
                    : ""}
                  , helping close local EV charging gaps with{" "}
                  <strong className="text-[#5EEAD4]">+{Math.round(site.marginal_sigma_kwh)} kWh/day</strong>.
                </>
              ) : (
                <>
                  Held as a <strong className="text-[#F5F2EB]">reserve candidate</strong> at this{" "}
                  <strong className="text-[#F5F2EB]">{parcelLabel.toLowerCase()}</strong>—ready to swap into the plan if you replace another site.
                </>
              )}
            </p>

            <div className="space-y-2.5 pt-2.5 border-t border-white/10">
              {[
                {
                  name: "Local Population",
                  valText: `${site.pop_density_km2.toLocaleString("en-IN")} / km²`,
                  pct: popBar,
                  col: "bg-[#A78BFA]",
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
                  col: "bg-[#FBBF24]",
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
                  col: "bg-[#38BDF8]",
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
                  col: "bg-[#2DD4BF]",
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
                      style={{ width: `${row.pct}%` }}
                    />
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Hardware Configuration Card */}
          <div className="rounded-xl bg-[#16141A]/90 border border-white/10 p-3.5 space-y-2.5">
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[#C4BDCA]">
              <span className="flex items-center gap-1.5">
                <Zap className="h-3.5 w-3.5 text-[#2DD4BF]" />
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
            <p className="text-[11px] text-[#B8B1BE]">
              {hasDc
                ? "Configured for rapid highway & commercial EV top-ups alongside local charging."
                : "Sized for neighborhood 2W/3W & passenger EV charging within local feeder limits."}
            </p>
          </div>

          {/* Rollout Status (visible once plan is confirmed) */}
          {tracked && (
            <div className="rounded-xl bg-[#16141A]/90 border border-white/10 p-3 space-y-2 text-xs">
              <div className="flex items-center justify-between">
                <span className="text-[#B8B1BE]">Rollout Status</span>
                {onStatusChange ? (
                  <select
                    value={tracked.status === "Cannot build" ? "Planned" : tracked.status}
                    onChange={(e) => void onStatusChange(tracked.site_id, e.target.value as SiteStatus)}
                    className="rounded-lg bg-[#0E1217] border border-white/15 px-2 py-1 text-xs font-semibold text-[#5EEAD4]"
                  >
                    {SITE_STATUS_LIST.map((st) => (
                      <option key={st} value={st}>
                        {st}
                      </option>
                    ))}
                  </select>
                ) : (
                  <span className="font-semibold text-[#5EEAD4]">{tracked.status}</span>
                )}
              </div>
              {tracked.override && (
                <div className="rounded-lg bg-cyan-500/10 border border-cyan-400/30 p-2 text-[11px] text-cyan-200">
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
