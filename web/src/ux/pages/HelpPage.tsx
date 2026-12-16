import React from "react";
import { Link } from "react-router-dom";
import {
  ArrowLeft,
  Calculator,
  Database,
  Fuel,
  Globe2,
  Layers,
  ShieldCheck,
  TrendingUp,
  Zap,
} from "lucide-react";
import { ThemeToggle } from "../components/ThemeToggle";

const DATA_SOURCES = [
  {
    tag: "VAHAN 4 · 1,372 RTOs",
    title: "EV Fleet & Registrations",
    detail:
      "MoRTH VAHAN 4 Dashboard across all 36 States/UTs (6.43M ELECTRIC(BOV) fleet across 2W, 3W, 4W, Bus & Other) + OpenCity city-level RTO series.",
  },
  {
    tag: "BEE / OSM · 50 m Dedup",
    title: "Public Charging Infrastructure",
    detail:
      "BEE / Ministry of Power National Registry & OSM Overpass telemetry (39,524 valid units deduplicated into 26,703 canonical stations).",
  },
  {
    tag: "WorldPop · VIIRS · IHMCL",
    title: "Spatial Demand & Highway Corridors",
    detail:
      "WorldPop 1 km population raster, NOAA/VIIRS 500 m nightlights, and IHMCL FASTag toll plazas (Jan 2026 full traffic + multi-month seasonality).",
  },
  {
    tag: "OSM Grid · 104k OMC (MIT)",
    title: "Electricity Network & Brownfield Sites",
    detail:
      "India OSM substations, transformers & HV transmission lines, paired with 104,881 validated OMC retail fuel outlets (IOCL, BPCL, HPCL, Nayara, JioBP, Shell).",
  },
];

const FORMULA_CARDS = [
  {
    weight: "55% Weight",
    title: "Capacity Deficit",
    formula: "max(0, Public Demand − Effective Supply) / Public Demand",
    desc: "Measures the unmet share of daily EV charging energy demand (kWh/day) across public stations.",
  },
  {
    weight: "25% Weight",
    title: "Spatial Coverage Gap",
    formula: "1 − (Covered Sub-Regions / Total Sub-Regions × 0.85)",
    desc: "Captures geographic blind spots where districts or planning zones lack operational public chargers.",
  },
  {
    weight: "20% Weight",
    title: "Accessibility Friction",
    formula: "1 − min(1, Stations per 10,000 EVs / 120)",
    desc: "Captures queueing and travel friction relative to a benchmark density of 120 stations per 10,000 active EVs.",
  },
  {
    weight: "Supply Model",
    title: "Effective Charging Supply",
    formula: "Σ (Connector kW × Efficiency × Uptime × Peak Hours/Day)",
    desc: "Models usable daily energy output rather than raw nameplate rating. Measured electricity appears only when live CPO logs are linked.",
  },
  {
    weight: "CapEx Model",
    title: "Estimated Cost to Close Gap",
    formula: "(Needed AC × AC Cost + Needed DC × DC Cost) × 1.22",
    desc: "Estimates capital for AC (7.4 kW) and DC (60 kW) units to close deficits, adding 22% for DISCOM grid upgrades and civil works.",
  },
];

export const HelpPage: React.FC = () => {
  return (
    <div className="min-h-screen bg-canvas text-ivory">
      {/* Top Navigation */}
      <header className="sticky top-0 z-20 border-b border-ash bg-rail/85 backdrop-blur-md">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-5 py-3 sm:px-8">
          <Link
            to="/"
            className="inline-flex items-center gap-1.5 rounded-full border border-ash bg-subpanel px-3.5 py-1.5 text-xs font-medium text-ivory hover:border-champagne hover:text-gold-text transition-colors"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            <span>Back to EV Control Room</span>
          </Link>

          <div className="flex items-center gap-3">
            <span className="hidden sm:inline text-xs font-medium text-stone">
              National Empirical Planning Platform
            </span>
            <ThemeToggle />
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-5 py-7 sm:px-8 space-y-6">
        {/* Hero Card + Key Coverage Strip */}
        <section className="rounded-xl border border-ash bg-rail p-6 shadow-sm space-y-5">
          <div className="space-y-2 max-w-3xl">
            <div className="inline-flex items-center gap-1.5 rounded-full bg-tint-gold border border-champagne/30 px-2.5 py-0.5 text-[11px] font-semibold text-gold-text">
              <ShieldCheck className="h-3.5 w-3.5" />
              <span>Methodology &amp; Empirical Reference</span>
            </div>
            <h1 className="text-2xl font-extrabold tracking-tight text-ivory">
              Methodology, Metric Formulas &amp; Data Sources
            </h1>
            <p className="text-sm text-stone leading-relaxed">
              VidyutPath is a transparent public-infrastructure planning console built on empirical
              registries, spatial optimization models, and validated time-series adoption forecasts.
            </p>
          </div>

          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 pt-1">
            <div className="rounded-lg border border-ash bg-subpanel px-4 py-3 flex items-center gap-3">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-tint-gold text-gold-text">
                <Zap className="h-4 w-4" />
              </span>
              <div>
                <div className="text-base font-extrabold text-ivory leading-tight">6.43M</div>
                <div className="text-[11px] text-stone">VAHAN BOVs · 1,372 RTOs</div>
              </div>
            </div>

            <div className="rounded-lg border border-ash bg-subpanel px-4 py-3 flex items-center gap-3">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-tint-gold text-gold-text">
                <Layers className="h-4 w-4" />
              </span>
              <div>
                <div className="text-base font-extrabold text-ivory leading-tight">26,703</div>
                <div className="text-[11px] text-stone">Stations · 39,524 Units</div>
              </div>
            </div>

            <div className="rounded-lg border border-ash bg-subpanel px-4 py-3 flex items-center gap-3">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-tint-gold text-gold-text">
                <Fuel className="h-4 w-4" />
              </span>
              <div>
                <div className="text-base font-extrabold text-ivory leading-tight">104,881</div>
                <div className="text-[11px] text-stone">OMC Fuel Brownfield Sites</div>
              </div>
            </div>

            <div className="rounded-lg border border-ash bg-subpanel px-4 py-3 flex items-center gap-3">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-tint-gold text-gold-text">
                <Globe2 className="h-4 w-4" />
              </span>
              <div>
                <div className="text-base font-extrabold text-ivory leading-tight">36 / 735</div>
                <div className="text-[11px] text-stone">States &amp; Districts</div>
              </div>
            </div>
          </div>
        </section>

        {/* Data Sources + Forecasting Honesty */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-stretch">
          <section className="lg:col-span-7 rounded-xl border border-ash bg-rail p-6 space-y-4">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-base font-bold flex items-center gap-2 text-ivory">
                <Database className="h-4 w-4 text-gold-text" />
                <span>Empirical Data Sources</span>
              </h2>
              <span className="text-[11px] font-medium text-stone">4 Core Layers</span>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {DATA_SOURCES.map((src) => (
                <div
                  key={src.title}
                  className="rounded-lg border border-ash bg-subpanel p-3.5 space-y-1.5"
                >
                  <span className="inline-block rounded bg-tint-gold px-2 py-0.5 text-[10px] font-bold tracking-wide text-gold-text">
                    {src.tag}
                  </span>
                  <div className="text-xs font-bold text-ivory">{src.title}</div>
                  <p className="text-[11.5px] text-stone leading-relaxed">{src.detail}</p>
                </div>
              ))}
            </div>
          </section>

          <section className="lg:col-span-5 rounded-xl border border-ash bg-rail p-6 flex flex-col justify-between gap-4">
            <div className="space-y-3.5">
              <h2 className="text-base font-bold flex items-center gap-2 text-ivory">
                <TrendingUp className="h-4 w-4 text-sage" />
                <span>Forecasting &amp; Capacity Honesty</span>
              </h2>

              <p className="text-xs text-stone leading-relaxed">
                2027–2035 projections blend SARIMAX, XGBoost, and Ridge ensembles across three
                adoption pathways validated with historical error-margin backtests (weighted Mean
                Absolute Percentage Error).
              </p>

              <div className="grid grid-cols-3 gap-2">
                {[
                  { label: "Low", sub: "P10 Band" },
                  { label: "Base", sub: "P50 Median" },
                  { label: "High", sub: "P90 Band" },
                ].map((p) => (
                  <div
                    key={p.label}
                    className="rounded-lg border border-ash bg-subpanel px-3 py-2 text-center"
                  >
                    <div className="text-xs font-bold text-ivory">{p.label}</div>
                    <div className="text-[10.5px] text-stone">{p.sub}</div>
                  </div>
                ))}
              </div>
            </div>

            <div className="rounded-lg bg-tint-amber border border-muted-amber/30 border-l-[3px] border-l-muted-amber px-3.5 py-3 text-xs text-muted-amber leading-relaxed">
              <strong>Capacity note:</strong> Supply figures represent{" "}
              <em>effective charging supply capacity (kWh/day)</em> modeled from rated hardware and
              uptime norms, rather than metered utility billing sessions.
            </div>
          </section>
        </div>

        {/* Metric Formula Reference */}
        <section className="rounded-xl border border-ash bg-rail p-6 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-base font-bold flex items-center gap-2 text-ivory">
              <Calculator className="h-4 w-4 text-gold-text" />
              <span>Metric Formula Reference</span>
            </h2>
            <span className="text-[11px] text-stone">
              Used across National Control Room &amp; State Workspaces
            </span>
          </div>

          {/* Lead Composite Card */}
          <div className="rounded-xl border border-champagne/35 bg-subpanel p-5 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-sm font-bold text-ivory">Composite Disparity Index (0% – 100%)</div>
              <span className="rounded-full bg-tint-gold px-2.5 py-0.5 text-[11px] font-bold text-gold-text">
                Primary Ranking Metric
              </span>
            </div>

            <div className="rounded-lg bg-graphite border border-ash/70 border-l-[3px] border-l-champagne px-3.5 py-2.5 font-mono text-xs text-gold-text overflow-x-auto">
              Index = (0.55 × Capacity Deficit) + (0.25 × Coverage Gap) + (0.20 × Accessibility Friction)
            </div>

            {/* Visual Weight Breakdown */}
            <div className="space-y-1.5">
              <div className="flex h-2 w-full overflow-hidden rounded-full bg-graphite">
                <div className="bg-dusty-coral" style={{ width: "55%" }} title="Capacity Deficit 55%" />
                <div className="bg-muted-amber" style={{ width: "25%" }} title="Coverage Gap 25%" />
                <div className="bg-champagne" style={{ width: "20%" }} title="Accessibility Friction 20%" />
              </div>
              <div className="flex flex-wrap gap-4 text-[11px] text-stone">
                <span>55% Capacity Deficit</span>
                <span>25% Spatial Coverage Gap</span>
                <span>20% Accessibility Friction</span>
              </div>
            </div>

            <p className="text-xs text-stone leading-relaxed">
              Encodes overall EV charging stress from 0% (well supplied) to 100% (severe shortage).
              Top-decile deficit regions receive diagonal hatching on the national map.
            </p>
          </div>

          {/* Component & Sizing Formula Grid */}
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {FORMULA_CARDS.map((card) => (
              <div
                key={card.title}
                className="rounded-xl border border-ash bg-subpanel p-4 flex flex-col justify-between gap-3"
              >
                <div className="space-y-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <div className="text-xs font-bold text-ivory">{card.title}</div>
                    <span className="shrink-0 rounded bg-tint-gold px-2 py-0.5 text-[10px] font-semibold text-gold-text">
                      {card.weight}
                    </span>
                  </div>
                  <div className="rounded-md bg-graphite border-l-[3px] border-l-champagne px-3 py-2 font-mono text-[11px] text-gold-text leading-snug">
                    {card.formula}
                  </div>
                </div>
                <p className="text-[11.5px] text-stone leading-relaxed">{card.desc}</p>
              </div>
            ))}
          </div>
        </section>

        {/* Territorial Boundaries & Attribution */}
        <section className="rounded-xl border border-ash bg-rail px-6 py-4 flex items-start gap-3 text-xs text-stone">
          <Globe2 className="h-5 w-5 text-gold-text shrink-0 mt-0.5" />
          <div className="leading-relaxed">
            <strong className="text-ivory">Official India Territorial Boundaries &amp; Licences:</strong>{" "}
            All choropleth and district drill-down layers render directly from Survey of India /
            official 36-State &amp; UT boundary polygons over a neutral theme-matched graticule
            without external third-party boundary tiles. OMC fuel pump dataset (104,882 outlets)
            sourced via ForceGT/india-fuel-pumps under the MIT License.
          </div>
        </section>
      </main>
    </div>
  );
};
