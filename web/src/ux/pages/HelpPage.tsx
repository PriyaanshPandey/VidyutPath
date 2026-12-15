import React from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, Calculator, Database, Globe2, TrendingUp } from "lucide-react";
import { ThemeToggle } from "../components/ThemeToggle";

const FORMULA_CARDS = [
  {
    title: "Composite Disparity Index",
    formula: "Index = (0.55 × Capacity Deficit) + (0.25 × Coverage Gap) + (0.20 × Accessibility Friction)",
    desc: "Encodes overall EV charging stress from 0% (well supplied) to 100% (severe shortage). Top-decile deficit regions receive diagonal hatching on the national map.",
  },
  {
    title: "Capacity Deficit (55% Weight)",
    formula: "Capacity Deficit = max(0, Public Demand − Effective Supply) / Public Demand",
    desc: "Measures the unmet share of daily EV charging energy demand across public stations.",
  },
  {
    title: "Spatial Coverage Gap (25% Weight)",
    formula: "Coverage Gap = 1 − (Covered Sub-Regions / Total Sub-Regions × 0.85)",
    desc: "Captures geographic blind spots where districts or planning zones lack operational public chargers.",
  },
  {
    title: "Accessibility Friction (20% Weight)",
    formula: "Accessibility Friction = 1 − min(1, Stations per 10,000 EVs / 120)",
    desc: "Captures queueing and travel friction relative to a benchmark density of 120 public stations per 10,000 active EVs.",
  },
  {
    title: "Effective Charging Supply Capacity",
    formula: "Effective Supply = Sum(Connector kW × Efficiency × Uptime × Peak Hours/Day)",
    desc: "Models usable daily energy output rather than nameplate rating. Measured electricity consumption appears only when live CPO session logs are linked.",
  },
  {
    title: "Estimated Cost to Close Gap",
    formula: "CapEx = (Needed AC × AC Unit Cost + Needed DC × DC Unit Cost) × 1.22",
    desc: "Estimates capital needed for AC (7.4 kW) and DC (60 kW) chargers to close deficits, adding 22% for DISCOM grid upgrades and civil commissioning.",
  },
];

export const HelpPage: React.FC = () => {
  return (
    <div className="min-h-screen bg-graphite text-ivory p-6">
      <div className="max-w-4xl mx-auto space-y-5">
        <div className="flex items-center justify-between">
          <Link
            to="/"
            className="inline-flex items-center gap-1.5 text-xs text-stone hover:text-gold-text"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            <span>Back to EV Control Room</span>
          </Link>
          <div className="flex items-center gap-3">
            <span className="hidden sm:inline text-xs text-stone">National Empirical Planning Platform</span>
            <ThemeToggle />
          </div>
        </div>

        <div className="bg-rail border border-ash rounded overflow-hidden divide-y divide-ash/70 shadow-xl">
          <div className="px-6 py-5 space-y-2">
            <h1 className="text-xl font-bold text-gold-text">
              Methodology, Metric Formulas & Data Sources
            </h1>
            <p className="text-sm text-stone">
              VidyutPath is a transparent public-infrastructure planning console built on empirical registries, spatial optimization models, and validated time-series adoption forecasts.
            </p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-ash/70">
            <section className="px-6 py-5 space-y-2.5">
              <h2 className="text-sm font-bold flex items-center gap-2 text-ivory">
                <Database className="h-4 w-4 text-gold-text" />
                <span>Empirical Data Sources</span>
              </h2>
              <ul className="text-xs text-stone space-y-1.5 list-disc pl-4">
                <li><strong className="text-ivory">EV Fleet & Registrations:</strong> VAHAN 4 Dashboard & OpenCity city-level RTO registries across 36 States/UTs.</li>
                <li><strong className="text-ivory">Public Charging Infrastructure:</strong> BEE / Ministry of Power National Registry & OSM Overpass telemetry.</li>
                <li><strong className="text-ivory">Spatial Demand Covariates:</strong> WorldPop 1 km population raster, NOAA/VIIRS 500m nightlights, IHMCL FASTag highway plazas.</li>
                <li><strong className="text-ivory">Electricity Network:</strong> India OSM substations/transformers & high-voltage transmission corridors.</li>
              </ul>
            </section>

            <section className="px-6 py-5 space-y-3">
              <h2 className="text-sm font-bold flex items-center gap-2 text-ivory">
                <TrendingUp className="h-4 w-4 text-sage" />
                <span>Forecasting & Capacity Honesty</span>
              </h2>
              <p className="text-xs text-stone leading-relaxed">
                2027–2035 projections blend SARIMAX, XGBoost, and Ridge ensembles across Low (P10), Base (P50), and High (P90) adoption pathways validated with historical error-margin backtests (weighted Mean Absolute Percentage Error).
              </p>
              <p className="text-xs text-muted-amber bg-tint-amber border-l-[3px] border-l-muted-amber px-3 py-2">
                <strong>Capacity note:</strong> Supply figures represent <em>effective charging supply capacity (kWh/day)</em> modeled from rated hardware and uptime norms, rather than metered utility billing sessions.
              </p>
            </section>
          </div>

          <section className="divide-y divide-ash/70">
            <div className="px-6 py-4 flex items-center gap-2">
              <Calculator className="h-4 w-4 text-gold-text" />
              <h2 className="text-sm font-bold text-ivory">Metric Formula Reference</h2>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-px bg-ash/70 text-xs">
              {FORMULA_CARDS.map((card) => (
                <div
                  key={card.title}
                  className="bg-subpanel px-6 py-4 space-y-2"
                >
                  <div className="font-semibold text-ivory">{card.title}</div>
                  <div className="bg-graphite border-l-[3px] border-l-champagne px-3 py-1.5 text-[11px] font-medium text-gold-text">
                    {card.formula}
                  </div>
                  <p className="text-stone leading-snug">{card.desc}</p>
                </div>
              ))}
            </div>
          </section>

          <section className="px-6 py-4 flex items-start gap-3 text-xs text-stone bg-charcoal/50">
            <Globe2 className="h-5 w-5 text-gold-text shrink-0 mt-0.5" />
            <div>
              <strong className="text-ivory">Official India Territorial Boundaries:</strong> All choropleth and district drill-down layers render directly from Survey of India / official 36-State & UT boundary polygons over a neutral dark graticule without external third-party boundary tiles.
            </div>
          </section>
        </div>
      </div>
    </div>
  );
};
