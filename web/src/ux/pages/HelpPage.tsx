import React from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, Database, Globe2, ShieldCheck, Sparkles } from "lucide-react";
import { ProvenanceBadge } from "../components/ProvenanceBadge";

export const HelpPage: React.FC = () => {
  return (
    <div className="min-h-screen bg-[#0E1217] text-[#E6EDF3] p-6">
      <div className="max-w-4xl mx-auto space-y-6">
        <div className="flex items-center justify-between">
          <Link
            to="/"
            className="inline-flex items-center gap-1.5 text-xs text-[#8B98A5] hover:text-[#2DD4BF]"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            <span>Back to EV Control Room</span>
          </Link>
          <span className="text-xs text-[#8B98A5]">Data as of 2026-03-31 · REAL Tier</span>
        </div>

        <div className="ux-panel rounded-2xl p-6 space-y-2">
          <h1 className="text-xl font-bold text-[#2DD4BF]">
            Methodology, Data Sources & Provenance Reference
          </h1>
          <p className="text-sm text-[#8B98A5]">
            VidyutPath is a transparent public-infrastructure planning console built over strictly empirical registries, spatial optimization models, and peer-reviewed forecasting backtests.
          </p>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <section className="ux-panel rounded-xl p-5 space-y-2.5">
            <h2 className="text-sm font-bold flex items-center gap-2">
              <Database className="h-4 w-4 text-[#2DD4BF]" />
              <span>Empirical Data Sources</span>
            </h2>
            <ul className="text-xs text-[#8B98A5] space-y-1.5 list-disc pl-4">
              <li><strong className="text-[#E6EDF3]">EV Fleet & Registrations:</strong> VAHAN 4 Dashboard & OpenCity city-level RTO registries across 36 States/UTs.</li>
              <li><strong className="text-[#E6EDF3]">Public Charging Infrastructure:</strong> BEE / Ministry of Power National Registry & OSM Overpass telemetry.</li>
              <li><strong className="text-[#E6EDF3]">Spatial Demand Covariates:</strong> WorldPop 1 km population raster, NOAA/VIIRS 500m nightlights, IHMCL FASTag highway plazas.</li>
              <li><strong className="text-[#E6EDF3]">Electricity Network:</strong> India OSM substations/transformers & high-voltage transmission corridors.</li>
            </ul>
          </section>

          <section className="ux-panel rounded-xl p-5 space-y-2.5">
            <h2 className="text-sm font-bold flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-sky-300" />
              <span>Disparity & Honesty Labels</span>
            </h2>
            <p className="text-xs text-[#8B98A5] leading-relaxed">
              The Control Room color ramp encodes effective disparity <code className="text-[#E6EDF3]">g_eff = 0.55·g_cap + 0.25·g_cov + 0.20·g_acc</code> using an enhanced 2-step floating catchment area (E2SFCA) capacity ratio.
            </p>
            <p className="text-xs text-amber-200/90 bg-amber-500/10 border border-amber-400/25 rounded-lg p-2.5">
              <strong>Honesty notice:</strong> Supply capacity is presented explicitly as <em>effective charging supply capacity (kWh/day)</em> — a modeled capacity estimate. Measured kWh consumption requires live CPO session feeds.
            </p>
          </section>
        </div>

        <section className="ux-panel rounded-xl p-5 space-y-3">
          <h2 className="text-sm font-bold flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-emerald-300" />
            <span>Provenance Legend</span>
          </h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 text-xs">
            {[
              { code: "OBS", desc: "Direct empirical observation from VAHAN/BEE/IHMCL." },
              { code: "FCST", desc: "Ensemble time-series forecast (SARIMAX + XGBoost + Ridge, 2027–2035)." },
              { code: "MODEL", desc: "Calculated by E2SFCA catchment, LP flow dispatch, or site placement." },
              { code: "FCST/MODEL", desc: "Modeled kWh demand scaled by forecast fleet trajectories." },
              { code: "ASSUM", desc: "PM E-DRIVE benchmark hardware, civil & grid hookup cost norms." },
              { code: "SYNTH", desc: "Synthetic benchmark datasets reserved strictly for isolated solver checks." },
            ].map((item) => (
              <div key={item.code} className="rounded-lg bg-[#0E1217] border border-white/10 p-3 space-y-1.5">
                <ProvenanceBadge code={item.code} />
                <p className="text-[#8B98A5] leading-snug">{item.desc}</p>
              </div>
            ))}
          </div>
        </section>

        <section className="ux-panel rounded-xl p-5 flex items-start gap-3 text-xs text-[#8B98A5]">
          <Globe2 className="h-5 w-5 text-[#2DD4BF] shrink-0 mt-0.5" />
          <div>
            <strong className="text-[#E6EDF3]">Official India Territorial Boundaries:</strong> All choropleth and district drill-down layers render directly from Survey of India / official 36-State & UT boundary polygons over a neutral dark graticule without external third-party boundary tiles.
          </div>
        </section>
      </div>
    </div>
  );
};
