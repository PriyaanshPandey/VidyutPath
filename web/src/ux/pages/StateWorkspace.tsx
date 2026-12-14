import React, { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  ClipboardList,
  FileText,
  Lock,
  MapPin,
  RotateCcw,
  Save,
  Send,
  ShieldAlert,
  Wrench,
  X,
} from "lucide-react";
import { uxApi } from "../api";
import { useAuth } from "../AuthContext";
import { ProposalPdfModal } from "../components/ProposalPdfModal";
import { MetricInfoButton } from "../components/MetricInfoButton";
import type {
  OverrideCheckResult,
  Proposal,
  SiteStatus,
  StatePlanBundle,
  TrackedSite,
  UxSummary,
} from "../types";
import { fmtCompact, fmtCrore, fmtEnergy } from "../utils";

type StepId = 1 | 2 | 3 | 4;

const STEPS: { id: StepId; label: string; desc: string }[] = [
  { id: 1, label: "1. Assess", desc: "State & district gap, AC/DC need, cost" },
  { id: 2, label: "2. Propose", desc: "Scope, ₹ ask, A4 PDF, Submit" },
  { id: 3, label: "3. Plan", desc: "Ranked districts & sites within grant" },
  { id: 4, label: "4. Execute", desc: "Track build status & pin replacements" },
];

const SITE_STATUS_LIST: SiteStatus[] = [
  "Planned",
  "Site verified",
  "Under installation",
  "Completed",
];

const PinReplaceModal: React.FC<{
  site: TrackedSite;
  districtsGeo: GeoJSON.FeatureCollection | null;
  onClose: () => void;
  onSubmitted: () => Promise<void>;
}> = ({ site, districtsGeo, onClose, onSubmitted }) => {
  const mapEl = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const markerRef = useRef<maplibregl.Marker | null>(null);

  const [reasonCategory, setReasonCategory] = useState("land");
  const [reasonNote, setReasonNote] = useState("");
  const [newLat, setNewLat] = useState<number>(Number((site.lat + 0.008).toFixed(5)));
  const [newLon, setNewLon] = useState<number>(Number((site.lon + 0.008).toFixed(5)));
  const [check, setCheck] = useState<OverrideCheckResult | null>(null);
  const [checking, setChecking] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  const runCheck = async (lat: number, lon: number) => {
    setChecking(true);
    try {
      const res = await uxApi.checkSiteOverride({
        state_code: site.state_code,
        city_id: site.city_id,
        district_name: site.district_name,
        original_site_id: site.site_id,
        new_lat: lat,
        new_lon: lon,
        orig_lat: site.lat,
        orig_lon: site.lon,
        orig_marginal_kwh: site.marginal_kwh,
      });
      setCheck(res);
    } finally {
      setChecking(false);
    }
  };

  useEffect(() => {
    void runCheck(newLat, newLon);
  }, []);

  useEffect(() => {
    if (!mapEl.current || mapRef.current) return;
    const map = new maplibregl.Map({
      container: mapEl.current,
      style: {
        version: 8,
        sources: {},
        layers: [{ id: "bg", type: "background", paint: { "background-color": "#0E1217" } }],
      },
      center: [site.lon, site.lat],
      zoom: 11.2,
      attributionControl: false,
    });
    map.on("load", () => {
      if (districtsGeo) {
        map.addSource("dist", { type: "geojson", data: districtsGeo });
        map.addLayer({
          id: "dist-fill",
          type: "fill",
          source: "dist",
          paint: { "fill-color": "#1E293B", "fill-opacity": 0.6 },
        });
        map.addLayer({
          id: "dist-line",
          type: "line",
          source: "dist",
          paint: { "line-color": "#2DD4BF", "line-width": 1.2 },
        });
      }
      // Original marker (red/muted)
      new maplibregl.Marker({ color: "#F43F5E" }).setLngLat([site.lon, site.lat]).addTo(map);
      // Draggable / clickable replacement marker (teal)
      const repMarker = new maplibregl.Marker({ color: "#2DD4BF", draggable: true })
        .setLngLat([newLon, newLat])
        .addTo(map);
      repMarker.on("dragend", () => {
        const ll = repMarker.getLngLat();
        const rLat = Number(ll.lat.toFixed(5));
        const rLon = Number(ll.lng.toFixed(5));
        setNewLat(rLat);
        setNewLon(rLon);
        void runCheck(rLat, rLon);
      });
      markerRef.current = repMarker;
    });

    map.on("click", (e) => {
      const rLat = Number(e.lngLat.lat.toFixed(5));
      const rLon = Number(e.lngLat.lng.toFixed(5));
      setNewLat(rLat);
      setNewLon(rLon);
      markerRef.current?.setLngLat([rLon, rLat]);
      void runCheck(rLat, rLon);
    });

    mapRef.current = map;
    return () => {
      map.remove();
      mapRef.current = null;
    };
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!reasonNote.trim()) return;
    setSubmitting(true);
    try {
      await uxApi.submitSiteOverride(site.site_id, {
        state_code: site.state_code,
        city_id: site.city_id,
        district_name: site.district_name,
        original_site_id: site.site_id,
        new_lat: newLat,
        new_lon: newLon,
        orig_lat: site.lat,
        orig_lon: site.lon,
        orig_marginal_kwh: site.marginal_kwh,
        reason_category: reasonCategory,
        reason_note: reasonNote,
      });
      await onSubmitted();
      onClose();
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <form
        onSubmit={handleSubmit}
        className="ux-fade-up w-full max-w-3xl rounded-2xl bg-[#151B22] border border-white/15 p-5 space-y-4 shadow-2xl"
      >
        <div className="flex items-start justify-between border-b border-white/10 pb-3">
          <div>
            <span className="text-[10px] font-semibold uppercase tracking-wider text-amber-300">
              Cannot Build — Logged Replacement Workflow
            </span>
            <h3 className="text-base font-bold text-[#E6EDF3]">
              Replace Site: {site.site_name} ({site.district_name})
            </h3>
            <p className="text-xs text-[#8B98A5]">
              Original site stays in audit history. Click map or type coordinates for live impact check.
            </p>
          </div>
          <button type="button" onClick={onClose} className="rounded-lg p-1.5 text-[#8B98A5] hover:text-[#E6EDF3]">
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="space-y-3">
            <div ref={mapEl} className="h-56 w-full rounded-xl border border-white/10 overflow-hidden" />
            <div className="grid grid-cols-2 gap-2 text-xs">
              <label className="block">
                <span className="text-[#8B98A5]">New Latitude</span>
                <input
                  type="number"
                  step="0.0001"
                  value={newLat}
                  onChange={(e) => {
                    const v = Number(e.target.value);
                    setNewLat(v);
                    markerRef.current?.setLngLat([newLon, v]);
                  }}
                  onBlur={() => void runCheck(newLat, newLon)}
                  className="mt-1 w-full rounded-lg bg-[#0E1217] border border-white/15 px-2.5 py-1.5 text-[#E6EDF3] tabular-nums"
                />
              </label>
              <label className="block">
                <span className="text-[#8B98A5]">New Longitude</span>
                <input
                  type="number"
                  step="0.0001"
                  value={newLon}
                  onChange={(e) => {
                    const v = Number(e.target.value);
                    setNewLon(v);
                    markerRef.current?.setLngLat([v, newLat]);
                  }}
                  onBlur={() => void runCheck(newLat, newLon)}
                  className="mt-1 w-full rounded-lg bg-[#0E1217] border border-white/15 px-2.5 py-1.5 text-[#E6EDF3] tabular-nums"
                />
              </label>
            </div>
          </div>

          <div className="space-y-3">
            <div>
              <label className="block text-xs text-[#8B98A5] mb-1">Infeasibility Reason</label>
              <select
                value={reasonCategory}
                onChange={(e) => setReasonCategory(e.target.value)}
                className="w-full rounded-lg bg-[#0E1217] border border-white/15 px-3 py-2 text-xs text-[#E6EDF3]"
              >
                <option value="land">Land / ROW unavailable</option>
                <option value="grid">HT feeder / transformer infeasible</option>
                <option value="permission">Local authority NOC withheld</option>
                <option value="safety">Fire / traffic safety hazard</option>
                <option value="other">Other operational reason</option>
              </select>
            </div>

            <div>
              <label className="block text-xs text-[#8B98A5] mb-1">Officer Justification Note *</label>
              <textarea
                required
                minLength={3}
                rows={3}
                value={reasonNote}
                onChange={(e) => setReasonNote(e.target.value)}
                placeholder="Document site inspection finding & municipal parcel ID..."
                className="w-full rounded-lg bg-[#0E1217] border border-white/15 px-3 py-2 text-xs text-[#E6EDF3]"
              />
            </div>

            {check && (
              <div className="rounded-xl bg-[#0E1217] border border-teal-400/30 p-3 space-y-1.5 text-xs tabular-nums">
                <div className="font-semibold text-[#2DD4BF] flex items-center justify-between">
                  <span>Live Impact & Spatial Check</span>
                  {checking && <span className="text-[10px] text-[#8B98A5]">Checking...</span>}
                </div>
                <div className="flex justify-between">
                  <span className="text-[#8B98A5]">Inside district polygon</span>
                  <span className={check.within_district ? "text-emerald-300" : "text-rose-300"}>
                    {check.within_district ? "Verified inside boundary" : "Outside district"}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[#8B98A5]">Snap-to-highway distance</span>
                  <span className="text-[#E6EDF3]">{check.snap_to_road_m} m</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[#8B98A5]">Min spacing to existing</span>
                  <span className="text-[#E6EDF3]">{check.min_spacing_m} m</span>
                </div>
                <div className="flex justify-between border-t border-white/10 pt-1.5">
                  <span className="text-[#8B98A5]">Δ Served demand vs original</span>
                  <span className={check.delta_served_kwh >= 0 ? "text-emerald-300 font-semibold" : "text-amber-300 font-semibold"}>
                    {check.delta_served_kwh >= 0 ? "+" : ""}
                    {check.delta_served_kwh} kWh/d ({check.delta_coverage_pct >= 0 ? "+" : ""}
                    {check.delta_coverage_pct}% cov)
                  </span>
                </div>
              </div>
            )}
          </div>
        </div>

        <div className="flex items-center justify-end gap-2 pt-2 border-t border-white/10">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg px-3.5 py-2 text-xs text-[#8B98A5] hover:text-[#E6EDF3]"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={submitting || !reasonNote.trim()}
            className="rounded-lg bg-amber-400 px-4 py-2 text-xs font-bold text-[#0E1217] hover:bg-amber-300 disabled:opacity-50"
          >
            {submitting ? "Logging Replacement..." : "Log Cannot Build & Flag Central"}
          </button>
        </div>
      </form>
    </div>
  );
};

export const StateWorkspace: React.FC = () => {
  const { code } = useParams<{ code: string }>();
  const { user, loading: authLoading } = useAuth();

  const [step, setStep] = useState<StepId>(1);
  const [summary, setSummary] = useState<UxSummary | null>(null);
  const [districtsGeo, setDistrictsGeo] = useState<GeoJSON.FeatureCollection | null>(null);
  const [planBundle, setPlanBundle] = useState<StatePlanBundle | null>(null);
  const [trackedSites, setTrackedSites] = useState<TrackedSite[]>([]);
  const [error, setError] = useState<string | null>(null);

  // Proposal form fields (Step 2)
  const [scopeMode, setScopeMode] = useState<"ALL_DISTRICTS" | "SELECTED_DISTRICTS">("ALL_DISTRICTS");
  const [selectedProposalDists, setSelectedProposalDists] = useState<string[]>([]);
  const [askCr, setAskCr] = useState<number>(100);
  const [narrative, setNarrative] = useState("");
  const [assumptions, setAssumptions] = useState("Standard PM E-DRIVE 30kW/60kW DC & feeder readiness within 500m.");
  const [savingProp, setSavingProp] = useState(false);
  const [pdfPropId, setPdfPropId] = useState<number | null>(null);

  // Plan selection (Step 3)
  const [checkedDists, setCheckedDists] = useState<Set<string>>(new Set());
  const [checkedSites, setCheckedSites] = useState<Set<string>>(new Set());
  const [confirmingPlan, setConfirmingPlan] = useState(false);

  // Execute replacement modal (Step 4)
  const [replacingSite, setReplacingSite] = useState<TrackedSite | null>(null);

  const authorized =
    user &&
    user.role === "STATE_OFFICER" &&
    (code?.toUpperCase() === user.iso_code?.toUpperCase() ||
      code?.toUpperCase() === user.state_code?.toUpperCase());

  const loadWorkspace = async () => {
    if (!code) return;
    setError(null);
    try {
      const [sRes, gjRes, spRes, sitesRes] = await Promise.all([
        uxApi.getSummary("state", code, 2026, "base"),
        uxApi.getDistrictsGeo(code, 2026, "base"),
        uxApi.getStatePlan(code, 2026, "base"),
        uxApi.listStateSites(code),
      ]);
      setSummary(sRes);
      setDistrictsGeo(gjRes);
      setPlanBundle(spRes);
      setTrackedSites(sitesRes.sites);

      if (spRes.proposal) {
        const p = spRes.proposal;
        setScopeMode(p.scope_mode);
        setSelectedProposalDists(p.selected_districts);
        setAskCr(p.ask_inr_cr);
        setNarrative(p.narrative_summary);
        setAssumptions(p.narrative_assumptions);
      } else {
        setAskCr(sRes.cost_to_close.total_inr_cr);
        setNarrative(
          `Statewide EV fast-charging corridor & urban cluster buildout for ${sRes.name} prioritizing top-deficit districts.`,
        );
      }

      if (spRes.selected_site_ids.length > 0) {
        setCheckedSites(new Set(spRes.selected_site_ids));
      } else {
        setCheckedSites(
          new Set(spRes.options.ranked_sites.filter((s) => s.is_open).map((s) => s.site_id)),
        );
      }
      if (spRes.selected_districts.length > 0) {
        setCheckedDists(new Set(spRes.selected_districts));
      } else {
        setCheckedDists(new Set(spRes.options.ranked_districts.map((d) => d.district_name)));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load state workspace");
    }
  };

  useEffect(() => {
    if (!authLoading && authorized) {
      void loadWorkspace();
    }
  }, [authLoading, authorized, code]);

  const proposal: Proposal | null = planBundle?.proposal ?? null;
  const allocatedCr = planBundle?.allocated_inr_cr ?? 0;
  const canStep3 = allocatedCr > 0 || (proposal && ["ALLOCATED", "PLAN_CONFIRMED", "IN_EXECUTION", "COMPLETED"].includes(proposal.status));
  const canStep4 = Boolean(planBundle?.plan_confirmed || trackedSites.length > 0);

  const distList = useMemo(() => {
    const feats = districtsGeo?.features ?? [];
    return feats
      .map((f) => ({
        code: String(f.properties?.district_code ?? ""),
        name: String(f.properties?.district_name ?? ""),
        evs: Number(f.properties?.evs ?? 0),
        chargers: Number(f.properties?.existing_chargers ?? 0),
        gap_pct: Number(f.properties?.gap_pct ?? 0),
        cost_cr: Number(f.properties?.cost_to_close_inr_cr ?? 0),
      }))
      .sort((a, b) => b.gap_pct - a.gap_pct);
  }, [districtsGeo]);

  if (authLoading) {
    return (
      <div className="min-h-screen bg-[#0E1217] flex items-center justify-center text-sm text-[#8B98A5]">
        Checking officer session...
      </div>
    );
  }

  if (!authorized) {
    return (
      <div className="min-h-screen bg-[#0E1217] text-[#E6EDF3] flex items-center justify-center p-6">
        <div className="ux-panel max-w-md rounded-2xl p-6 text-center space-y-4">
          <ShieldAlert className="h-10 w-10 text-rose-400 mx-auto" />
          <h1 className="text-lg font-bold">403 — State Workspace Access Restricted</h1>
          <p className="text-xs text-[#8B98A5]">
            Only the signed-in State Nodal Officer for <strong>{code?.toUpperCase()}</strong> may access or edit this planning workspace.
          </p>
          <div className="flex items-center justify-center gap-3 pt-2">
            <Link to="/" className="rounded-lg border border-white/15 px-3.5 py-2 text-xs text-[#E6EDF3] hover:bg-white/5">
              Control Room
            </Link>
            {user?.role === "STATE_OFFICER" ? (
              <Link
                to={`/state/${user.iso_code || user.state_code}`}
                className="rounded-lg bg-[#2DD4BF] px-3.5 py-2 text-xs font-semibold text-[#0E1217]"
              >
                Open My State ({user.iso_code})
              </Link>
            ) : (
              <Link to="/login" className="rounded-lg bg-[#2DD4BF] px-3.5 py-2 text-xs font-semibold text-[#0E1217]">
                Officer Sign In
              </Link>
            )}
          </div>
        </div>
      </div>
    );
  }

  const saveDraft = async (): Promise<Proposal | null> => {
    setSavingProp(true);
    try {
      const res = await uxApi.saveProposal({
        state_code: code!,
        scope_mode: scopeMode,
        selected_districts: selectedProposalDists,
        ask_inr_cr: askCr,
        narrative_summary: narrative,
        narrative_assumptions: assumptions,
        target_year: 2026,
        scenario: "base",
      });
      await loadWorkspace();
      return res.proposal;
    } finally {
      setSavingProp(false);
    }
  };

  const handleSubmitProposal = async () => {
    let targetId = proposal?.id;
    if (!targetId) {
      const created = await saveDraft();
      targetId = created?.id;
    } else if (proposal && ["DRAFT", "RETURNED"].includes(proposal.status)) {
      await saveDraft();
    }
    if (targetId) {
      await uxApi.submitProposal(targetId);
      await loadWorkspace();
    }
  };

  const handleConfirmPlan = async () => {
    setConfirmingPlan(true);
    try {
      await uxApi.confirmStatePlan(code!, {
        selected_districts: Array.from(checkedDists),
        selected_site_ids: Array.from(checkedSites),
        target_year: 2026,
        scenario: "base",
      });
      await loadWorkspace();
      setStep(4);
    } finally {
      setConfirmingPlan(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#0E1217] text-[#E6EDF3] flex flex-col">
      {/* Top Strip with Allocation Status */}
      <header className="border-b border-white/10 bg-[#151B22] px-6 py-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <Link to="/" className="rounded-lg p-1.5 border border-white/10 text-[#8B98A5] hover:text-[#2DD4BF]">
            <ArrowLeft className="h-4 w-4" />
          </Link>
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-wider text-[#2DD4BF]">
              State Planning Workspace · {summary?.iso_code ?? code}
            </div>
            <h1 className="text-base font-bold">{summary?.name ?? code} EV Charging Mission</h1>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3 text-xs tabular-nums">
          <div className="rounded-lg bg-[#0E1217] border border-teal-400/30 px-3 py-1.5">
            {allocatedCr > 0 ? (
              <span className="text-teal-300 font-semibold">
                {fmtCrore(allocatedCr)} allocated of {fmtCrore(planBundle?.asked_inr_cr ?? askCr)} asked
              </span>
            ) : (
              <span className="text-[#8B98A5]">
                Status:{" "}
                <strong className="text-[#E6EDF3]">{proposal?.status ?? "NOT STARTED"}</strong>
                {proposal?.reference_no ? ` · ${proposal.reference_no}` : ""}
              </span>
            )}
          </div>
          <Link to="/help" className="text-[#8B98A5] hover:text-[#E6EDF3]">
            Methodology
          </Link>
        </div>
      </header>

      {proposal?.status === "RETURNED" && proposal.review_comment && (
        <div className="bg-rose-500/15 border-b border-rose-400/30 px-6 py-2.5 text-xs text-rose-200 flex items-center gap-2">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>
            <strong>Central Review Returned:</strong> {proposal.review_comment}
          </span>
        </div>
      )}

      {error && (
        <div className="mx-6 mt-4 rounded-xl bg-rose-500/15 border border-rose-400/40 p-3 text-xs text-rose-200">
          {error}
        </div>
      )}

      <div className="flex-1 grid grid-cols-1 lg:grid-cols-12 gap-5 p-6 max-w-7xl w-full mx-auto">
        {/* Left Stepper */}
        <aside className="lg:col-span-3 space-y-2">
          {STEPS.map((st) => {
            const locked = (st.id === 3 && !canStep3) || (st.id === 4 && !canStep4);
            const active = step === st.id;
            return (
              <button
                key={st.id}
                type="button"
                disabled={locked}
                onClick={() => setStep(st.id)}
                title={
                  locked
                    ? st.id === 3
                      ? "Unlocked once Central Officer confirms state allocation"
                      : "Confirm district & site plan in Step 3 first"
                    : undefined
                }
                className={`w-full text-left rounded-xl p-3.5 border transition-all ${
                  active
                    ? "bg-teal-500/15 border-[#2DD4BF]/60"
                    : locked
                      ? "bg-[#151B22]/40 border-white/5 opacity-50 cursor-not-allowed"
                      : "bg-[#151B22] border-white/10 hover:border-white/25"
                }`}
              >
                <div className="flex items-center justify-between text-xs font-bold">
                  <span className={active ? "text-[#2DD4BF]" : "text-[#E6EDF3]"}>{st.label}</span>
                  {locked && <Lock className="h-3.5 w-3.5 text-[#8B98A5]" />}
                </div>
                <p className="text-[11px] text-[#8B98A5] mt-1">{st.desc}</p>
              </button>
            );
          })}
        </aside>

        {/* Main Workspace Panel */}
        <main className="lg:col-span-9 ux-panel rounded-2xl p-5 space-y-5">
          {/* STEP 1: ASSESS */}
          {step === 1 && summary && (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-base font-bold">Step 1 — State & District Disparity Assessment</h2>
                <button
                  type="button"
                  onClick={() => setStep(2)}
                  className="rounded-lg bg-[#2DD4BF] px-3.5 py-1.5 text-xs font-semibold text-[#0E1217] hover:bg-teal-300"
                >
                  Build Proposal →
                </button>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 tabular-nums">
                <div className="rounded-xl bg-[#0E1217] border border-white/10 p-3">
                  <div className="flex justify-between text-[11px] text-[#8B98A5]">
                    <span>Active EVs</span>
                    <MetricInfoButton
                      spec={{
                        title: "Active EV Fleet",
                        summary: "Registered EVs across 2W, 3W, 4W & HD classes.",
                        formula: "Valid VAHAN & State RTO Stock",
                      }}
                    />
                  </div>
                  <div className="text-lg font-bold mt-1">{fmtCompact(summary.evs)}</div>
                </div>
                <div className="rounded-xl bg-[#0E1217] border border-white/10 p-3">
                  <div className="flex justify-between text-[11px] text-[#8B98A5]">
                    <span>Existing Chargers</span>
                    <MetricInfoButton
                      spec={{
                        title: "Existing Chargers",
                        summary: "Operational public stations in state registry.",
                        formula: "AC Slow + AC Fast + DC Fast + DC Ultra",
                      }}
                    />
                  </div>
                  <div className="text-lg font-bold mt-1">{summary.existing_chargers}</div>
                </div>
                <div className="rounded-xl bg-[#0E1217] border border-white/10 p-3">
                  <div className="flex justify-between text-[11px] text-[#8B98A5]">
                    <span>Disparity Index</span>
                    <MetricInfoButton
                      spec={{
                        title: "Disparity Index",
                        summary: "Composite regional charging stress index.",
                        formula: "0.55 × Capacity + 0.25 × Coverage + 0.20 × Access",
                      }}
                    />
                  </div>
                  <div className="text-lg font-bold text-amber-300 mt-1">{summary.gap_pct}%</div>
                </div>
                <div className="rounded-xl bg-[#0E1217] border border-teal-400/30 p-3">
                  <div className="flex justify-between text-[11px] text-[#8B98A5]">
                    <span>Cost to Close</span>
                    <MetricInfoButton
                      spec={{
                        title: "Estimated Cost to Close Gap",
                        summary: "Hardware CapEx + 22% DISCOM feeder/civil works.",
                        formula: "(AC × Unit Cost + DC × Unit Cost) × 1.22",
                      }}
                    />
                  </div>
                  <div className="text-lg font-bold text-[#2DD4BF] mt-1">
                    {fmtCrore(summary.cost_to_close.total_inr_cr)}
                  </div>
                </div>
              </div>

              <div className="rounded-xl border border-white/10 overflow-hidden">
                <div className="max-h-96 overflow-y-auto">
                  <table className="w-full text-left text-xs tabular-nums">
                    <thead className="bg-[#0E1217] text-[#8B98A5] sticky top-0">
                      <tr>
                        <th className="px-3 py-2">District</th>
                        <th className="px-3 py-2">Active EVs</th>
                        <th className="px-3 py-2">Chargers</th>
                        <th className="px-3 py-2">Gap %</th>
                        <th className="px-3 py-2 text-right">Est. Cost</th>
                      </tr>
                    </thead>
                    <tbody>
                      {distList.map((d) => (
                        <tr key={d.code} className="border-t border-white/5 hover:bg-white/[0.03]">
                          <td className="px-3 py-2 font-medium">{d.name}</td>
                          <td className="px-3 py-2">{fmtCompact(d.evs)}</td>
                          <td className="px-3 py-2">{d.chargers}</td>
                          <td className="px-3 py-2 text-amber-300">{d.gap_pct.toFixed(1)}%</td>
                          <td className="px-3 py-2 text-right text-[#2DD4BF]">{fmtCrore(d.cost_cr)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

          {/* STEP 2: PROPOSE */}
          {step === 2 && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-base font-bold">Step 2 — Build & Submit Investment Proposal</h2>
                {proposal?.id && (
                  <button
                    type="button"
                    onClick={() => setPdfPropId(proposal.id)}
                    className="flex items-center gap-1.5 rounded-lg border border-teal-400/40 bg-teal-500/15 px-3 py-1.5 text-xs font-semibold text-teal-200 hover:bg-teal-500/25"
                  >
                    <FileText className="h-3.5 w-3.5" />
                    <span>Preview & Download A4 PDF</span>
                  </button>
                )}
              </div>

              {proposal && !["DRAFT", "RETURNED"].includes(proposal.status) ? (
                <div className="rounded-xl bg-[#0E1217] border border-emerald-400/30 p-4 space-y-2 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-bold text-emerald-300 flex items-center gap-1.5">
                      <CheckCircle2 className="h-4 w-4" />
                      Proposal Submitted & Locked — {proposal.reference_no}
                    </span>
                    <span className="text-[#8B98A5] tabular-nums">Ask: {fmtCrore(proposal.ask_inr_cr)}</span>
                  </div>
                  <p className="text-[#8B98A5]">{proposal.narrative_summary}</p>
                  {proposal.status === "SUBMITTED" && (
                    <button
                      type="button"
                      onClick={async () => {
                        await uxApi.withdrawProposal(proposal.id);
                        await loadWorkspace();
                      }}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-white/15 px-3 py-1.5 text-xs text-[#E6EDF3] hover:bg-white/5"
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      <span>Withdraw to Revise</span>
                    </button>
                  )}
                </div>
              ) : (
                <div className="space-y-3.5 text-xs">
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <label className="block">
                      <span className="text-[#8B98A5]">Scope Coverage</span>
                      <select
                        value={scopeMode}
                        onChange={(e) => setScopeMode(e.target.value as "ALL_DISTRICTS" | "SELECTED_DISTRICTS")}
                        className="mt-1 w-full rounded-lg bg-[#0E1217] border border-white/15 px-3 py-2 text-[#E6EDF3]"
                      >
                        <option value="ALL_DISTRICTS">All Districts ({distList.length})</option>
                        <option value="SELECTED_DISTRICTS">Selected High-Deficit Districts</option>
                      </select>
                    </label>
                    <label className="block">
                      <span className="text-[#8B98A5]">
                        Investment Ask (₹ Cr) — Model Need: {fmtCrore(summary?.cost_to_close.total_inr_cr ?? askCr)}
                      </span>
                      <input
                        type="number"
                        step="0.5"
                        min={1}
                        value={askCr}
                        onChange={(e) => setAskCr(Math.max(1, Number(e.target.value) || 1))}
                        className="mt-1 w-full rounded-lg bg-[#0E1217] border border-white/15 px-3 py-2 font-semibold text-[#2DD4BF] tabular-nums"
                      />
                    </label>
                  </div>

                  {scopeMode === "SELECTED_DISTRICTS" && (
                    <div className="rounded-lg bg-[#0E1217] border border-white/10 p-3 max-h-36 overflow-y-auto grid grid-cols-2 sm:grid-cols-3 gap-1.5">
                      {distList.map((d) => (
                        <label key={d.code} className="flex items-center gap-1.5 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={selectedProposalDists.includes(d.name)}
                            onChange={(e) =>
                              setSelectedProposalDists((prev) =>
                                e.target.checked ? [...prev, d.name] : prev.filter((x) => x !== d.name),
                              )
                            }
                            className="accent-[#2DD4BF]"
                          />
                          <span className="truncate">{d.name}</span>
                        </label>
                      ))}
                    </div>
                  )}

                  <label className="block">
                    <span className="text-[#8B98A5]">Executive Narrative</span>
                    <textarea
                      rows={3}
                      value={narrative}
                      onChange={(e) => setNarrative(e.target.value)}
                      className="mt-1 w-full rounded-lg bg-[#0E1217] border border-white/15 px-3 py-2 text-[#E6EDF3]"
                    />
                  </label>

                  <label className="block">
                    <span className="text-[#8B98A5]">Assumptions & DISCOM Readiness Notes</span>
                    <input
                      type="text"
                      value={assumptions}
                      onChange={(e) => setAssumptions(e.target.value)}
                      className="mt-1 w-full rounded-lg bg-[#0E1217] border border-white/15 px-3 py-2 text-[#E6EDF3]"
                    />
                  </label>

                  <div className="flex flex-wrap items-center gap-3 pt-2">
                    <button
                      type="button"
                      disabled={savingProp}
                      onClick={() => void saveDraft()}
                      className="flex items-center gap-1.5 rounded-lg border border-white/15 bg-white/5 px-4 py-2 font-semibold hover:bg-white/10"
                    >
                      <Save className="h-3.5 w-3.5" />
                      <span>Save Draft & Generate Preview</span>
                    </button>
                    <button
                      type="button"
                      disabled={savingProp}
                      onClick={() => void handleSubmitProposal()}
                      className="flex items-center gap-1.5 rounded-lg bg-[#2DD4BF] px-4 py-2 font-bold text-[#0E1217] hover:bg-teal-300"
                    >
                      <Send className="h-3.5 w-3.5" />
                      <span>Submit Official Proposal</span>
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}

          {/* STEP 3: PLAN */}
          {step === 3 && planBundle && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-base font-bold">Step 3 — Ranked Districts & Candidate Sites</h2>
                  <p className="text-xs text-[#8B98A5]">
                    Tick districts and candidate sites to fund within {fmtCrore(allocatedCr)} allocation.
                  </p>
                </div>
                <button
                  type="button"
                  disabled={confirmingPlan}
                  onClick={() => void handleConfirmPlan()}
                  className="flex items-center gap-1.5 rounded-lg bg-[#2DD4BF] px-4 py-2 text-xs font-bold text-[#0E1217] hover:bg-teal-300"
                >
                  <ClipboardList className="h-3.5 w-3.5" />
                  <span>{confirmingPlan ? "Confirming..." : `Confirm Plan (${checkedSites.size} sites)`}</span>
                </button>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 max-h-60 overflow-y-auto">
                {planBundle.options.ranked_districts.map((d) => (
                  <label
                    key={d.city_id}
                    className="flex items-center justify-between rounded-xl bg-[#0E1217] border border-white/10 p-3 text-xs cursor-pointer"
                  >
                    <div className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={checkedDists.has(d.district_name)}
                        onChange={(e) => {
                          const next = new Set(checkedDists);
                          if (e.target.checked) next.add(d.district_name);
                          else next.delete(d.district_name);
                          setCheckedDists(next);
                        }}
                        className="accent-[#2DD4BF]"
                      />
                      <div>
                        <div className="font-semibold text-[#E6EDF3]">{d.district_name}</div>
                        <div className="text-[11px] text-[#8B98A5] tabular-nums">
                          {d.open_sites} recommended sites · +{fmtEnergy(d.added_kwh_day)}
                        </div>
                      </div>
                    </div>
                    <span className="font-bold text-[#2DD4BF] tabular-nums">{fmtCrore(d.spend_inr_cr)}</span>
                  </label>
                ))}
              </div>

              <div className="rounded-xl border border-white/10 overflow-hidden max-h-72 overflow-y-auto">
                <table className="w-full text-left text-xs tabular-nums">
                  <thead className="bg-[#0E1217] text-[#8B98A5] sticky top-0">
                    <tr>
                      <th className="px-3 py-2">Fund</th>
                      <th className="px-3 py-2">Rank</th>
                      <th className="px-3 py-2">Candidate Site</th>
                      <th className="px-3 py-2">District</th>
                      <th className="px-3 py-2">Impact</th>
                      <th className="px-3 py-2 text-right">CapEx</th>
                    </tr>
                  </thead>
                  <tbody>
                    {planBundle.options.ranked_sites.map((s) => (
                      <tr key={s.site_id} className="border-t border-white/5">
                        <td className="px-3 py-2">
                          <input
                            type="checkbox"
                            checked={checkedSites.has(s.site_id)}
                            onChange={(e) => {
                              const next = new Set(checkedSites);
                              if (e.target.checked) next.add(s.site_id);
                              else next.delete(s.site_id);
                              setCheckedSites(next);
                            }}
                            className="accent-[#2DD4BF]"
                          />
                        </td>
                        <td className="px-3 py-2 font-mono text-[#8B98A5]">#{s.state_priority_rank}</td>
                        <td className="px-3 py-2 font-medium">{s.site_name}</td>
                        <td className="px-3 py-2 text-[#8B98A5]">{s.district_name}</td>
                        <td className="px-3 py-2 text-teal-300">+{Math.round(s.marginal_sigma_kwh)} kWh/d</td>
                        <td className="px-3 py-2 text-right">₹{s.spend_lakh.toFixed(1)} L</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* STEP 4: EXECUTE */}
          {step === 4 && (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-base font-bold flex items-center gap-2">
                    <Wrench className="h-4 w-4 text-[#2DD4BF]" />
                    Step 4 — Site Rollout Execution & Replacement Log
                  </h2>
                  <p className="text-xs text-[#8B98A5]">
                    Advance installation milestones or mark infeasible sites “Cannot build” to pin a verified replacement.
                  </p>
                </div>
              </div>

              <div className="space-y-2.5 max-h-[520px] overflow-y-auto pr-1">
                {trackedSites.map((s) => (
                  <div
                    key={s.site_id}
                    className="rounded-xl bg-[#0E1217] border border-white/10 p-3.5 flex flex-wrap items-center justify-between gap-3 text-xs"
                  >
                    <div>
                      <div className="font-semibold text-[#E6EDF3] flex items-center gap-2">
                        <span>{s.site_name}</span>
                        <span className="text-[10px] font-mono text-[#8B98A5]">({s.district_name})</span>
                      </div>
                      <div className="text-[11px] text-[#8B98A5] tabular-nums mt-0.5">
                        +{Math.round(s.marginal_kwh)} kWh/d · ₹{(s.cost_inr / 100000).toFixed(1)} L
                        {s.override && (
                          <span className="ml-2 text-amber-300">
                            · Replaced ({s.override.reason_category}: Δ{s.override.delta_served_kwh} kWh/d)
                          </span>
                        )}
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      {s.status === "Cannot build" ? (
                        <span className="rounded-lg bg-amber-500/20 border border-amber-400/40 px-2.5 py-1 font-semibold text-amber-300">
                          Replaced (Flagged Central)
                        </span>
                      ) : (
                        <>
                          <select
                            value={s.status}
                            onChange={async (e) => {
                              await uxApi.updateSiteStatus(s.site_id, e.target.value);
                              await loadWorkspace();
                            }}
                            className="rounded-lg bg-[#151B22] border border-white/15 px-2.5 py-1.5 text-xs text-[#E6EDF3]"
                          >
                            {SITE_STATUS_LIST.map((st) => (
                              <option key={st} value={st}>
                                {st}
                              </option>
                            ))}
                          </select>
                          <button
                            type="button"
                            onClick={() => setReplacingSite(s)}
                            className="flex items-center gap-1 rounded-lg border border-rose-400/40 bg-rose-500/15 px-2.5 py-1.5 text-xs font-semibold text-rose-200 hover:bg-rose-500/25"
                          >
                            <MapPin className="h-3.5 w-3.5" />
                            <span>Cannot build</span>
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </main>
      </div>

      {pdfPropId !== null && <ProposalPdfModal proposalId={pdfPropId} onClose={() => setPdfPropId(null)} />}
      {replacingSite && (
        <PinReplaceModal
          site={replacingSite}
          districtsGeo={districtsGeo}
          onClose={() => setReplacingSite(null)}
          onSubmitted={loadWorkspace}
        />
      )}
    </div>
  );
};
