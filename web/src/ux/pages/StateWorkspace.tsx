import React, { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowLeft,
  ClipboardList,
  FileText,
  Lock,
  MapPin,
  Plus,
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
import { SiteExplainSidebar } from "../components/SiteExplainSidebar";
import { ThemeToggle } from "../components/ThemeToggle";
import {
  toWorkspacePoints,
  WorkspaceDistrictMap,
  type WorkspaceSitePoint,
} from "../components/WorkspaceDistrictMap";
import type {
  OverrideCheckResult,
  Proposal,
  RankedSiteOption,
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

function fmtDistM(meters: number): string {
  if (!Number.isFinite(meters) || meters < 0) return "—";
  if (meters < 1000) return `${Math.round(meters)} m`;
  return `${(meters / 1000).toFixed(2)} km`;
}

const PinReplaceModal: React.FC<{
  site: TrackedSite;
  districtsGeo: GeoJSON.FeatureCollection | null;
  chargersGeo: GeoJSON.FeatureCollection | null;
  highwaysGeo: GeoJSON.FeatureCollection | null;
  sites: WorkspaceSitePoint[];
  onClose: () => void;
  onSubmitted: () => Promise<void>;
}> = ({ site, districtsGeo, chargersGeo, highwaysGeo, sites, onClose, onSubmitted }) => {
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

  const handleMovePin = (lat: number, lon: number) => {
    setNewLat(lat);
    setNewLon(lon);
    void runCheck(lat, lon);
  };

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

  const origKwh = Math.max(1, Math.round(site.marginal_kwh || 320));
  const estKwh = check ? Math.round(check.estimated_served_kwh) : origKwh;
  const retentionPct = Math.min(125, Math.max(10, Math.round((estKwh / origKwh) * 100)));

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <form
        onSubmit={handleSubmit}
        className="ux-fade-up w-full max-w-4xl rounded-md bg-rail border border-ash p-5 space-y-4 shadow-2xl max-h-[92vh] overflow-y-auto"
      >
        <div className="flex items-start justify-between border-b border-ash pb-3">
          <div>
            <span className="text-[10.5px] font-bold uppercase tracking-wider text-muted-amber">
              Cannot Build — Logged Replacement Pin & Spatial Check
            </span>
            <h3 className="text-lg font-extrabold text-ivory mt-0.5">
              Replace Site: {site.site_name} ({site.district_name})
            </h3>
            <p className="text-xs text-stone">
              Drag the gold pin or click anywhere on the zoomed district map to test a replacement parcel.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close replacement modal"
            className="rounded p-1.5 text-stone hover:text-ivory hover:bg-soft-charcoal"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          {/* Left: Real Zoomed District Map with Existing Chargers, Highways & Draggable Pin */}
          <div className="lg:col-span-7 space-y-3">
            <WorkspaceDistrictMap
              districtsGeo={districtsGeo}
              chargersGeo={chargersGeo}
              highwaysGeo={highwaysGeo}
              focusedDistrict={site.district_name}
              sites={sites}
              selectedSiteId={site.site_id}
              heightClass="h-[320px]"
              replaceMode={{
                origLat: site.lat,
                origLon: site.lon,
                customLat: newLat,
                customLon: newLon,
                onMovePin: handleMovePin,
              }}
            />
            <div className="grid grid-cols-2 divide-x divide-ash/70 border border-ash rounded overflow-hidden bg-graphite text-xs">
              <label className="block px-3 py-2">
                <span className="text-[10.5px] font-semibold uppercase tracking-wider text-stone">
                  Replacement Latitude
                </span>
                <input
                  type="number"
                  step="0.0001"
                  value={newLat}
                  onChange={(e) => setNewLat(Number(e.target.value))}
                  onBlur={() => void runCheck(newLat, newLon)}
                  className="mt-1 w-full bg-transparent text-sm font-bold text-ivory tabular-nums focus:outline-none"
                />
              </label>
              <label className="block px-3 py-2">
                <span className="text-[10.5px] font-semibold uppercase tracking-wider text-stone">
                  Replacement Longitude
                </span>
                <input
                  type="number"
                  step="0.0001"
                  value={newLon}
                  onChange={(e) => setNewLon(Number(e.target.value))}
                  onBlur={() => void runCheck(newLat, newLon)}
                  className="mt-1 w-full bg-transparent text-sm font-bold text-ivory tabular-nums focus:outline-none"
                />
              </label>
            </div>
          </div>

          {/* Right: Reason + Clean Telemetry Impact Verification */}
          <div className="lg:col-span-5 space-y-3">
            <div>
              <label className="block text-[11px] font-semibold uppercase tracking-wider text-stone mb-1">
                Infeasibility Reason
              </label>
              <select
                value={reasonCategory}
                onChange={(e) => setReasonCategory(e.target.value)}
                className="w-full rounded bg-graphite border border-ash px-3 py-2 text-xs font-medium text-ivory focus:border-champagne focus:outline-none"
              >
                <option value="land">Land / ROW unavailable</option>
                <option value="grid">HT feeder / transformer infeasible</option>
                <option value="permission">Local authority NOC withheld</option>
                <option value="safety">Fire / traffic safety hazard</option>
                <option value="other">Other operational reason</option>
              </select>
            </div>

            <div>
              <label className="block text-[11px] font-semibold uppercase tracking-wider text-stone mb-1">
                Officer Justification Note *
              </label>
              <textarea
                required
                minLength={3}
                rows={3}
                value={reasonNote}
                onChange={(e) => setReasonNote(e.target.value)}
                placeholder="Document site inspection finding & municipal parcel ID..."
                className="w-full rounded bg-graphite border border-ash px-3 py-2 text-xs text-ivory placeholder:text-stone/60 focus:border-champagne focus:outline-none"
              />
            </div>

            {check && (
              <div className="border border-ash rounded overflow-hidden bg-graphite divide-y divide-ash/70 text-xs tabular-nums">
                <div className="px-3.5 py-2.5 flex items-center justify-between bg-charcoal">
                  <span className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-gold-text">
                    <span>Spatial & Yield Impact</span>
                    <MetricInfoButton
                      align="left"
                      spec={{
                        title: "Replacement Spatial Verification",
                        summary:
                          "Evaluates whether the new parcel sits inside the sanctioned district, proximity to mapped National Highways, spacing from existing chargers, and retained energy yield.",
                        formula: "Est. Yield = Orig_kWh × Road_Factor × Spacing × exp(-Shift / 18km)",
                        liveBreakdown: `Displacement: ${check.shift_km} km from original site`,
                      }}
                    />
                  </span>
                  {checking ? (
                    <span className="text-[10.5px] text-stone">Evaluating...</span>
                  ) : (
                    <span
                      className={`rounded px-2 py-0.5 text-[10px] font-bold border ${
                        check.within_district
                          ? "bg-tint-sage border-sage/50 text-sage"
                          : "bg-tint-coral border-dusty-coral/50 text-dusty-coral"
                      }`}
                    >
                      {check.within_district ? "IN DISTRICT" : "OUTSIDE DISTRICT"}
                    </span>
                  )}
                </div>

                {/* Retained Yield Comparison Bar */}
                <div className="px-3.5 py-3">
                  <div className="flex items-center justify-between text-[11px] mb-1">
                    <span className="text-ivory-soft">Retained Served Demand</span>
                    <span
                      className={`font-bold ${
                        check.delta_served_kwh >= 0 ? "text-sage" : "text-muted-amber"
                      }`}
                    >
                      {estKwh} kWh/d ({check.delta_served_kwh >= 0 ? "+" : ""}
                      {check.delta_served_kwh} vs orig)
                    </span>
                  </div>
                  <div className="h-2 w-full rounded-full bg-charcoal overflow-hidden">
                    <div
                      className={`h-full rounded-full transition-all duration-300 ${
                        retentionPct >= 85 ? "bg-sage" : "bg-muted-amber"
                      }`}
                      style={{ width: `${Math.min(100, retentionPct)}%` }}
                    />
                  </div>
                </div>

                <div className="grid grid-cols-3 divide-x divide-ash/70 text-center">
                  <div className="p-2.5">
                    <div className="text-[10px] text-stone">Move Shift</div>
                    <div className="text-xs font-bold text-ivory mt-0.5">{check.shift_km} km</div>
                  </div>
                  <div className="p-2.5">
                    <div className="text-[10px] text-stone">Highway Snap</div>
                    <div className="text-xs font-bold text-ivory mt-0.5">
                      {fmtDistM(check.snap_to_road_m)}
                    </div>
                  </div>
                  <div className="p-2.5">
                    <div className="text-[10px] text-stone">Nearest Charger</div>
                    <div className="text-xs font-bold text-ivory mt-0.5">
                      {fmtDistM(check.min_spacing_m)}
                    </div>
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>

        <div className="flex items-center justify-end gap-2 pt-2 border-t border-ash">
          <button
            type="button"
            onClick={onClose}
            className="rounded px-4 py-2 text-xs font-medium text-stone hover:text-ivory hover:bg-soft-charcoal"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={submitting || !reasonNote.trim()}
            className="rounded bg-muted-amber px-4 py-2 text-xs font-bold text-[#0E1418] hover:opacity-90 disabled:opacity-50"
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
  const [chargersGeo, setChargersGeo] = useState<GeoJSON.FeatureCollection | null>(null);
  const [highwaysGeo, setHighwaysGeo] = useState<GeoJSON.FeatureCollection | null>(null);
  const [planBundle, setPlanBundle] = useState<StatePlanBundle | null>(null);
  const [trackedSites, setTrackedSites] = useState<TrackedSite[]>([]);
  const [error, setError] = useState<string | null>(null);

  // Interactive district zoom & site explainability sidebar
  const [focusedDistrict, setFocusedDistrict] = useState<string | null>(null);
  const [selectedSiteId, setSelectedSiteId] = useState<string | null>(null);
  const [onlyRecommended, setOnlyRecommended] = useState<boolean>(false);

  // Proposal form fields (Step 2)
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [creatingNewProposal, setCreatingNewProposal] = useState<boolean>(false);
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
      const [sRes, gjRes, spRes, sitesRes, chRes, hwRes, propRes] = await Promise.all([
        uxApi.getSummary("state", code, 2026, "base"),
        uxApi.getDistrictsGeo(code, 2026, "base"),
        uxApi.getStatePlan(code, 2026, "base"),
        uxApi.listStateSites(code),
        uxApi.getChargersGeo(code).catch(() => null),
        uxApi.getHighwaysGeo().catch(() => null),
        uxApi.listProposals().catch(() => ({ proposals: [] as Proposal[] })),
      ]);
      setSummary(sRes);
      setDistrictsGeo(gjRes);
      setPlanBundle(spRes);
      setTrackedSites(sitesRes.sites);
      setProposals(propRes.proposals ?? []);
      if (chRes) setChargersGeo(chRes);
      if (hwRes) setHighwaysGeo(hwRes);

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

  const workspaceSites = useMemo<WorkspaceSitePoint[]>(
    () => toWorkspacePoints(planBundle?.options.ranked_sites ?? [], trackedSites),
    [planBundle, trackedSites],
  );

  const selectedRankedSite = useMemo<RankedSiteOption | null>(() => {
    if (!selectedSiteId || !planBundle) return null;
    return planBundle.options.ranked_sites.find((s) => s.site_id === selectedSiteId) ?? null;
  }, [selectedSiteId, planBundle]);

  const selectedTrackedSite = useMemo<TrackedSite | null>(() => {
    if (!selectedSiteId) return null;
    return trackedSites.find((t) => t.site_id === selectedSiteId) ?? null;
  }, [selectedSiteId, trackedSites]);

  const filteredRankedSites = useMemo(() => {
    const all = planBundle?.options.ranked_sites ?? [];
    return all.filter((s) => {
      if (focusedDistrict && s.district_name !== focusedDistrict) return false;
      if (onlyRecommended && !s.is_open) return false;
      return true;
    });
  }, [planBundle, focusedDistrict, onlyRecommended]);

  const handleSelectSite = (siteId: string) => {
    setSelectedSiteId(siteId);
    const match = planBundle?.options.ranked_sites.find((s) => s.site_id === siteId);
    if (match?.district_name) {
      setFocusedDistrict(match.district_name);
    }
  };

  if (authLoading) {
    return (
      <div className="min-h-screen bg-graphite flex items-center justify-center text-sm text-stone">
        Checking officer session...
      </div>
    );
  }

  if (!authorized) {
    return (
      <div className="min-h-screen bg-graphite text-ivory flex items-center justify-center p-6">
        <div className="ux-panel max-w-md rounded-md p-6 text-center space-y-4">
          <ShieldAlert className="h-10 w-10 text-dusty-coral mx-auto" />
          <h1 className="text-lg font-bold">403 — State Workspace Access Restricted</h1>
          <p className="text-xs text-stone">
            Only the signed-in State Nodal Officer for <strong>{code?.toUpperCase()}</strong> may access or edit this planning workspace.
          </p>
          <div className="flex items-center justify-center gap-3 pt-2">
            <Link to="/" className="rounded border border-ash px-3.5 py-2 text-xs text-ivory hover:bg-charcoal">
              Control Room
            </Link>
            {user?.role === "STATE_OFFICER" ? (
              <Link
                to={`/state/${user.iso_code || user.state_code}`}
                className="rounded bg-champagne px-3.5 py-2 text-xs font-semibold text-[#0E1418] hover:opacity-90"
              >
                Open My State ({user.iso_code})
              </Link>
            ) : (
              <Link to="/login" className="rounded bg-champagne px-3.5 py-2 text-xs font-semibold text-[#0E1418] hover:opacity-90">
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
      setCreatingNewProposal(false);
      return res.proposal;
    } finally {
      setSavingProp(false);
    }
  };

  const handleSubmitProposal = async () => {
    const saved = await saveDraft();
    const targetId = saved?.id ?? proposal?.id;
    if (targetId) {
      await uxApi.submitProposal(targetId);
      await loadWorkspace();
      setCreatingNewProposal(false);
    }
  };

  const startFreshProposal = () => {
    const needCr = summary?.cost_to_close.total_inr_cr ?? askCr;
    const remainingCr = Math.max(5, Math.round((needCr - allocatedCr) * 10) / 10);
    setScopeMode("ALL_DISTRICTS");
    setSelectedProposalDists([]);
    setAskCr(allocatedCr > 0 && remainingCr > 0 ? remainingCr : needCr);
    setNarrative(
      `Supplementary EV fast-charging corridor & district deployment proposal for ${summary?.name ?? code}.`,
    );
    setAssumptions("Standard PM E-DRIVE 30kW/60kW DC & feeder readiness within 500m.");
    setCreatingNewProposal(true);
  };

  const statusPillCls = (st?: string) => {
    if (st === "ALLOCATED" || st === "PLAN_CONFIRMED" || st === "COMPLETED" || st === "IN_EXECUTION") {
      return "bg-tint-sage border-sage/50 text-sage";
    }
    if (st === "SUBMITTED") return "bg-tint-gold border-champagne/50 text-gold-text";
    if (st === "RETURNED") return "bg-tint-coral border-dusty-coral/50 text-dusty-coral";
    return "bg-tint-amber border-muted-amber/50 text-muted-amber";
  };

  const askedCrDisplay = planBundle?.asked_inr_cr || proposal?.ask_inr_cr || 0;
  const fundedPct = askedCrDisplay > 0 ? Math.min(100, Math.round((allocatedCr / askedCrDisplay) * 100)) : 0;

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
    <div
      className={`min-h-screen bg-graphite text-ivory flex flex-col transition-[padding] duration-200 ${
        selectedRankedSite ? "lg:pr-[374px]" : ""
      }`}
    >
      {/* Top Strip with Allocation Status */}
      <header className="border-b border-ash bg-rail px-6 py-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <Link to="/" className="rounded p-1.5 border border-ash bg-graphite text-stone hover:text-gold-text hover:bg-soft-charcoal transition-colors">
            <ArrowLeft className="h-4 w-4" />
          </Link>
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-wider text-gold-text">
              State Planning Workspace · {summary?.iso_code ?? code}
            </div>
            <h1 className="text-base font-bold text-ivory">{summary?.name ?? code} EV Charging Mission</h1>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5 text-xs tabular-nums">
          <div className="flex items-center divide-x divide-ash rounded bg-graphite border border-ash overflow-hidden">
            <div className="flex items-center gap-2 px-3 py-1.5">
              <span className="text-stone">Asked:</span>
              <strong className="text-ivory">
                {askedCrDisplay > 0 ? fmtCrore(askedCrDisplay) : "Not submitted"}
              </strong>
            </div>
            <div className="flex items-center gap-2 px-3 py-1.5 bg-tint-gold">
              <span className="text-stone">Sanctioned:</span>
              <strong className="text-gold-text">{fmtCrore(allocatedCr)}</strong>
              {askedCrDisplay > 0 && (
                <span className="rounded bg-charcoal px-1.5 py-0.5 text-[10px] font-bold text-ivory">
                  {fundedPct}%
                </span>
              )}
            </div>
          </div>
          <div className={`rounded border px-2.5 py-1.5 text-[11px] font-bold ${statusPillCls(proposal?.status)}`}>
            {proposal ? `${proposal.status}${proposal.reference_no ? ` · ${proposal.reference_no}` : ""}` : "NO PROPOSAL"}
          </div>
          <Link to="/help" className="text-stone hover:text-gold-text ml-1">
            Methodology
          </Link>
          <ThemeToggle />
        </div>
      </header>

      {proposal?.status === "RETURNED" && proposal.review_comment && (
        <div className="bg-tint-coral border-b border-dusty-coral/50 px-6 py-2.5 text-xs text-dusty-coral flex items-center gap-2">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>
            <strong>Central Review Returned:</strong> {proposal.review_comment}
          </span>
        </div>
      )}

      {error && (
        <div className="mx-6 mt-4 rounded bg-tint-coral border border-dusty-coral/60 p-3 text-xs text-dusty-coral">
          {error}
        </div>
      )}

      <div className="flex-1 grid grid-cols-1 lg:grid-cols-12 gap-5 p-5 max-w-[1600px] w-full mx-auto">
        {/* Left Stepper */}
        <aside className="lg:col-span-2">
          <div className="bg-rail border border-ash rounded overflow-hidden divide-y divide-ash/70">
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
                  className={`w-full text-left px-3.5 py-3.5 transition-colors ${
                    active
                      ? "bg-tint-gold border-l-[3px] border-l-champagne"
                      : locked
                        ? "bg-graphite/50 opacity-50 cursor-not-allowed"
                        : "hover:bg-charcoal/70"
                  }`}
                >
                  <div className="flex items-center justify-between text-xs font-bold">
                    <span className={active ? "text-gold-text" : "text-ivory"}>{st.label}</span>
                    {locked && <Lock className="h-3.5 w-3.5 text-stone" />}
                  </div>
                  <p className={`text-[11px] mt-1 ${active ? "text-ivory-soft" : "text-stone"}`}>{st.desc}</p>
                </button>
              );
            })}
          </div>
        </aside>

        {/* Main Workspace Panel */}
        <main className="lg:col-span-10 min-w-0 ux-panel rounded-md p-5 space-y-5">
          {/* STEP 1: ASSESS */}
          {step === 1 && summary && (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-base font-bold text-ivory">Step 1 — State & District Disparity Assessment</h2>
                <button
                  type="button"
                  onClick={() => setStep(2)}
                  className="rounded bg-champagne px-3.5 py-1.5 text-xs font-semibold text-[#0E1418] hover:opacity-90"
                >
                  Build Proposal →
                </button>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-ash/70 border border-ash rounded overflow-hidden tabular-nums bg-graphite">
                <div className="px-4 py-3">
                  <div className="flex justify-between text-[11px] text-stone">
                    <span>Active EVs</span>
                    <MetricInfoButton
                      spec={{
                        title: "Active EV Fleet",
                        summary: "Registered EVs across 2W, 3W, 4W & HD classes.",
                        formula: "Valid VAHAN & State RTO Stock",
                      }}
                    />
                  </div>
                  <div className="text-lg font-bold text-ivory mt-1">{fmtCompact(summary.evs)}</div>
                </div>
                <div className="px-4 py-3 bg-tint-sage">
                  <div className="flex justify-between text-[11px] text-stone">
                    <span>Existing Chargers</span>
                    <MetricInfoButton
                      spec={{
                        title: "Existing Chargers",
                        summary: "Operational public stations in state registry.",
                        formula: "AC Slow + AC Fast + DC Fast + DC Ultra",
                      }}
                    />
                  </div>
                  <div className="text-lg font-bold text-sage mt-1">{summary.existing_chargers}</div>
                </div>
                <div className="px-4 py-3 bg-tint-amber">
                  <div className="flex justify-between text-[11px] text-stone">
                    <span>Disparity Index</span>
                    <MetricInfoButton
                      spec={{
                        title: "Disparity Index",
                        summary: "Composite regional charging stress index.",
                        formula: "0.55 × Capacity + 0.25 × Coverage + 0.20 × Access",
                      }}
                    />
                  </div>
                  <div className="text-lg font-bold text-muted-amber mt-1">{summary.gap_pct}%</div>
                </div>
                <div className="px-4 py-3 bg-tint-gold">
                  <div className="flex justify-between text-[11px] text-stone">
                    <span>Cost to Close</span>
                    <MetricInfoButton
                      spec={{
                        title: "Estimated Cost to Close Gap",
                        summary: "Hardware CapEx + 22% DISCOM feeder/civil works.",
                        formula: "(AC × Unit Cost + DC × Unit Cost) × 1.22",
                      }}
                    />
                  </div>
                  <div className="text-lg font-bold text-gold-text mt-1">
                    {fmtCrore(summary.cost_to_close.total_inr_cr)}
                  </div>
                </div>
              </div>

              <div className="space-y-4">
                <WorkspaceDistrictMap
                  districtsGeo={districtsGeo}
                  chargersGeo={chargersGeo}
                  highwaysGeo={highwaysGeo}
                  focusedDistrict={focusedDistrict}
                  sites={workspaceSites}
                  selectedSiteId={selectedSiteId}
                  onSelectSite={handleSelectSite}
                  onSelectDistrict={(dName) => setFocusedDistrict(dName)}
                  heightClass="h-[520px]"
                />
                <div className="rounded border border-ash bg-graphite overflow-hidden">
                  <div className="max-h-72 overflow-y-auto">
                    <table className="w-full text-left text-xs tabular-nums">
                      <thead className="bg-charcoal text-stone sticky top-0">
                        <tr>
                          <th className="px-3 py-2">District</th>
                          <th className="px-3 py-2">Active EVs</th>
                          <th className="px-3 py-2">Chargers</th>
                          <th className="px-3 py-2">Gap %</th>
                          <th className="px-3 py-2 text-right">Est. Cost</th>
                        </tr>
                      </thead>
                      <tbody>
                        {distList.map((d) => {
                          const isFoc = focusedDistrict === d.name;
                          return (
                            <tr
                              key={d.code}
                              onClick={() => setFocusedDistrict(isFoc ? null : d.name)}
                              className={`border-t border-ash/60 cursor-pointer transition-colors ${
                                isFoc ? "bg-tint-gold" : "hover:bg-soft-charcoal"
                              }`}
                            >
                              <td className="px-3 py-2 font-medium text-ivory">{d.name}</td>
                              <td className="px-3 py-2 text-stone">{fmtCompact(d.evs)}</td>
                              <td className="px-3 py-2 text-stone">{d.chargers}</td>
                              <td className="px-3 py-2 text-muted-amber">{d.gap_pct.toFixed(1)}%</td>
                              <td className="px-3 py-2 text-right text-gold-text">{fmtCrore(d.cost_cr)}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* STEP 2: PROPOSE */}
          {step === 2 && (
            <div className="space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-base font-bold text-ivory">Step 2 — Proposals, Funding Tracker & Submissions</h2>
                  <p className="text-xs text-stone">
                    Create new investment proposals, track historical submissions, and compare Requested vs Sanctioned ₹ Cr.
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={startFreshProposal}
                    className="flex items-center gap-1.5 rounded bg-champagne px-3.5 py-1.5 text-xs font-bold text-[#0E1418] hover:opacity-90"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    <span>Create New Proposal</span>
                  </button>
                  {proposal?.id && (
                    <button
                      type="button"
                      onClick={() => setPdfPropId(proposal.id)}
                      className="flex items-center gap-1.5 rounded border border-champagne/50 bg-charcoal px-3 py-1.5 text-xs font-semibold text-gold-text hover:bg-soft-charcoal"
                    >
                      <FileText className="h-3.5 w-3.5" />
                      <span>Latest A4 PDF</span>
                    </button>
                  )}
                </div>
              </div>

              {/* Asked vs Sanctioned Funding Overview */}
              <div className="grid grid-cols-1 sm:grid-cols-3 divide-y sm:divide-y-0 sm:divide-x divide-ash/70 border border-ash rounded overflow-hidden text-xs tabular-nums bg-graphite">
                <div className="px-4 py-3">
                  <div className="text-[11px] uppercase tracking-wider text-stone">Model Full Gap Cost</div>
                  <div className="text-lg font-extrabold text-ivory mt-1">
                    {fmtCrore(summary?.cost_to_close.total_inr_cr ?? 0)}
                  </div>
                </div>
                <div className="px-4 py-3 bg-tint-amber">
                  <div className="text-[11px] uppercase tracking-wider text-stone">Latest Proposal Asked</div>
                  <div className="text-lg font-extrabold text-muted-amber mt-1">
                    {askedCrDisplay > 0 ? fmtCrore(askedCrDisplay) : "₹0.0 Cr"}
                  </div>
                </div>
                <div className="px-4 py-3 bg-tint-sage">
                  <div className="text-[11px] uppercase tracking-wider text-stone">Central Grant Got</div>
                  <div className="flex items-baseline gap-2 mt-1">
                    <span className="text-lg font-extrabold text-sage">{fmtCrore(allocatedCr)}</span>
                    {askedCrDisplay > 0 && (
                      <span className="text-[11px] text-ivory-soft">({fundedPct}% of ask)</span>
                    )}
                  </div>
                </div>
              </div>

              {/* All Proposals History & Statuses */}
              {proposals.length > 0 && (
                <div className="rounded border border-ash bg-graphite overflow-hidden">
                  <div className="px-3.5 py-2.5 border-b border-ash bg-charcoal flex items-center justify-between text-xs">
                    <span className="font-bold text-ivory">
                      Proposal History & Live Status ({proposals.length})
                    </span>
                    <span className="text-[11px] text-stone">Newest first</span>
                  </div>
                  <div className="divide-y divide-ash/60 max-h-64 overflow-y-auto">
                    {proposals.map((p) => (
                      <div
                        key={p.id}
                        className="p-3.5 flex flex-wrap items-center justify-between gap-3 text-xs hover:bg-soft-charcoal/50"
                      >
                        <div className="space-y-1 min-w-0">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-bold text-ivory">
                              {p.reference_no || `Draft Proposal #${p.id}`}
                            </span>
                            <span className="rounded bg-charcoal border border-ash px-1.5 py-0.5 text-[10px] font-mono text-ivory-soft">
                              v{p.version}
                            </span>
                            <span className={`rounded border px-2 py-0.5 text-[10px] font-bold ${statusPillCls(p.status)}`}>
                              {p.status}
                            </span>
                          </div>
                          <div className="text-[11px] text-stone tabular-nums">
                            Asked: <strong className="text-ivory">{fmtCrore(p.ask_inr_cr)}</strong> ·
                            Sanctioned: <strong className="text-sage">{fmtCrore(p.allocated_inr_cr)}</strong> ·
                            Scope: {p.scope_mode === "ALL_DISTRICTS" ? "All Districts" : `${p.selected_districts.length} Districts`}
                          </div>
                          {p.review_comment && (
                            <div className="text-[11px] text-muted-amber">
                              Central Note: {p.review_comment}
                            </div>
                          )}
                        </div>

                        <div className="flex flex-wrap items-center gap-2 shrink-0">
                          <button
                            type="button"
                            onClick={() => setPdfPropId(p.id)}
                            className="inline-flex items-center gap-1 rounded border border-ash bg-charcoal px-2.5 py-1 text-[11px] font-medium text-ivory hover:bg-soft-charcoal"
                          >
                            <FileText className="h-3 w-3 text-gold-text" />
                            <span>A4 PDF</span>
                          </button>
                          {p.status === "SUBMITTED" && (
                            <button
                              type="button"
                              onClick={async () => {
                                await uxApi.withdrawProposal(p.id);
                                await loadWorkspace();
                              }}
                              className="inline-flex items-center gap-1 rounded border border-muted-amber/50 bg-tint-amber px-2.5 py-1 text-[11px] font-medium text-muted-amber hover:opacity-90"
                            >
                              <RotateCcw className="h-3 w-3" />
                              <span>Withdraw</span>
                            </button>
                          )}
                          {["DRAFT", "RETURNED"].includes(p.status) && (
                            <button
                              type="button"
                              onClick={() => {
                                setScopeMode(p.scope_mode);
                                setSelectedProposalDists(p.selected_districts);
                                setAskCr(p.ask_inr_cr);
                                setNarrative(p.narrative_summary);
                                setAssumptions(p.narrative_assumptions);
                                setCreatingNewProposal(true);
                              }}
                              className="inline-flex items-center gap-1 rounded bg-tint-gold border border-champagne/50 px-2.5 py-1 text-[11px] font-semibold text-gold-text hover:opacity-90"
                            >
                              <span>Resume Edit</span>
                            </button>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Create New / Edit Active Draft Composer */}
              {(creatingNewProposal || !proposal || ["DRAFT", "RETURNED"].includes(proposal.status)) && (
                <div className="rounded border border-champagne/45 bg-graphite p-4 space-y-3.5 text-xs">
                  <div className="flex items-center justify-between border-b border-ash pb-2">
                    <span className="font-bold text-gold-text">
                      {proposal && ["DRAFT", "RETURNED"].includes(proposal.status) && !creatingNewProposal
                        ? `Editing Active ${proposal.status} (${proposal.reference_no || `v${proposal.version}`})`
                        : "New Investment Proposal"}
                    </span>
                    {creatingNewProposal && proposals.length > 0 && (
                      <button
                        type="button"
                        onClick={() => setCreatingNewProposal(false)}
                        className="text-[11px] text-stone hover:text-ivory"
                      >
                        Cancel
                      </button>
                    )}
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <label className="block">
                      <span className="text-stone">Scope Coverage</span>
                      <select
                        value={scopeMode}
                        onChange={(e) => setScopeMode(e.target.value as "ALL_DISTRICTS" | "SELECTED_DISTRICTS")}
                        className="mt-1 w-full rounded bg-charcoal border border-ash px-3 py-2 text-ivory focus:border-champagne focus:outline-none"
                      >
                        <option value="ALL_DISTRICTS">All Districts ({distList.length})</option>
                        <option value="SELECTED_DISTRICTS">Selected High-Deficit Districts</option>
                      </select>
                    </label>
                    <label className="block">
                      <span className="text-stone">
                        Investment Ask (₹ Cr) — Model Need: {fmtCrore(summary?.cost_to_close.total_inr_cr ?? askCr)}
                      </span>
                      <input
                        type="number"
                        step="0.5"
                        min={1}
                        value={askCr}
                        onChange={(e) => setAskCr(Math.max(1, Number(e.target.value) || 1))}
                        className="mt-1 w-full rounded bg-charcoal border border-ash px-3 py-2 font-semibold text-gold-text tabular-nums focus:border-champagne focus:outline-none"
                      />
                    </label>
                  </div>

                  {scopeMode === "SELECTED_DISTRICTS" && (
                    <div className="rounded bg-charcoal border border-ash p-3 max-h-36 overflow-y-auto grid grid-cols-2 sm:grid-cols-3 gap-1.5">
                      {distList.map((d) => (
                        <label key={d.code} className="flex items-center gap-1.5 cursor-pointer text-ivory">
                          <input
                            type="checkbox"
                            checked={selectedProposalDists.includes(d.name)}
                            onChange={(e) =>
                              setSelectedProposalDists((prev) =>
                                e.target.checked ? [...prev, d.name] : prev.filter((x) => x !== d.name),
                              )
                            }
                            className="accent-champagne"
                          />
                          <span className="truncate">{d.name}</span>
                        </label>
                      ))}
                    </div>
                  )}

                  <label className="block">
                    <span className="text-stone">Executive Narrative</span>
                    <textarea
                      rows={3}
                      value={narrative}
                      onChange={(e) => setNarrative(e.target.value)}
                      className="mt-1 w-full rounded bg-charcoal border border-ash px-3 py-2 text-ivory focus:border-champagne focus:outline-none"
                    />
                  </label>

                  <label className="block">
                    <span className="text-stone">Assumptions & DISCOM Readiness Notes</span>
                    <input
                      type="text"
                      value={assumptions}
                      onChange={(e) => setAssumptions(e.target.value)}
                      className="mt-1 w-full rounded bg-charcoal border border-ash px-3 py-2 text-ivory focus:border-champagne focus:outline-none"
                    />
                  </label>

                  <div className="flex flex-wrap items-center gap-3 pt-2">
                    <button
                      type="button"
                      disabled={savingProp}
                      onClick={() => void saveDraft()}
                      className="flex items-center gap-1.5 rounded border border-ash bg-charcoal px-4 py-2 font-semibold text-ivory hover:bg-soft-charcoal"
                    >
                      <Save className="h-3.5 w-3.5" />
                      <span>Save Draft</span>
                    </button>
                    <button
                      type="button"
                      disabled={savingProp}
                      onClick={() => void handleSubmitProposal()}
                      className="flex items-center gap-1.5 rounded bg-champagne px-4 py-2 font-bold text-[#0E1418] hover:opacity-90"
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
                  <h2 className="text-base font-bold text-ivory">Step 3 — Ranked Districts & Candidate Sites</h2>
                  <p className="text-xs text-stone">
                    Select a district to inspect recommended sites alongside existing chargers, then click any site pin or row for detailed factor explainability.
                  </p>
                </div>
                <button
                  type="button"
                  disabled={confirmingPlan}
                  onClick={() => void handleConfirmPlan()}
                  className="flex items-center gap-1.5 rounded bg-champagne px-4 py-2 text-xs font-bold text-[#0E1418] hover:opacity-90"
                >
                  <ClipboardList className="h-3.5 w-3.5" />
                  <span>{confirmingPlan ? "Confirming..." : `Confirm Plan (${checkedSites.size} sites)`}</span>
                </button>
              </div>

              {/* District Selection Strip */}
              <div className="border border-ash rounded overflow-hidden bg-ash/60 max-h-48 overflow-y-auto grid grid-cols-1 md:grid-cols-3 gap-px">
                {planBundle.options.ranked_districts.map((d) => {
                  const isFocused = focusedDistrict === d.district_name;
                  return (
                    <div
                      key={d.city_id}
                      onClick={() => setFocusedDistrict(isFocused ? null : d.district_name)}
                      className={`flex items-center justify-between px-3 py-2.5 text-xs cursor-pointer transition-colors ${
                        isFocused
                          ? "bg-tint-gold border-l-[3px] border-l-champagne"
                          : "bg-graphite hover:bg-charcoal"
                      }`}
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        <input
                          type="checkbox"
                          checked={checkedDists.has(d.district_name)}
                          onClick={(e) => e.stopPropagation()}
                          onChange={(e) => {
                            const next = new Set(checkedDists);
                            if (e.target.checked) next.add(d.district_name);
                            else next.delete(d.district_name);
                            setCheckedDists(next);
                          }}
                          className="accent-champagne shrink-0"
                        />
                        <div className="min-w-0">
                          <div className="font-semibold text-ivory truncate">{d.district_name}</div>
                          <div className="text-[10.5px] text-stone tabular-nums">
                            {d.open_sites} recommended · +{fmtEnergy(d.added_kwh_day)}
                          </div>
                        </div>
                      </div>
                      <span className="font-bold text-gold-text tabular-nums shrink-0 ml-2">
                        {fmtCrore(d.spend_inr_cr)}
                      </span>
                    </div>
                  );
                })}
              </div>

              {/* Full-Width Zoomed District Map + Interactive Ranked Sites Below */}
              <div className="space-y-4">
                <WorkspaceDistrictMap
                  districtsGeo={districtsGeo}
                  chargersGeo={chargersGeo}
                  highwaysGeo={highwaysGeo}
                  focusedDistrict={focusedDistrict}
                  sites={workspaceSites}
                  selectedSiteId={selectedSiteId}
                  onSelectSite={handleSelectSite}
                  onSelectDistrict={(dName) => setFocusedDistrict(dName)}
                  heightClass="h-[560px]"
                />

                <div className="space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div className="inline-flex items-stretch rounded bg-graphite border border-ash divide-x divide-ash overflow-hidden">
                      <button
                        type="button"
                        onClick={() => setFocusedDistrict(null)}
                        className={`px-3 py-1.5 text-[11px] font-semibold transition-colors ${
                          !focusedDistrict
                            ? "bg-tint-gold text-gold-text"
                            : "text-stone hover:text-ivory hover:bg-charcoal"
                        }`}
                      >
                        All Districts
                      </button>
                      {focusedDistrict && (
                        <span className="bg-tint-gold px-3 py-1.5 text-[11px] font-semibold text-ivory">
                          {focusedDistrict} ({filteredRankedSites.length})
                        </span>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={() => setOnlyRecommended((v) => !v)}
                      className={`rounded px-3 py-1.5 text-[11px] font-semibold border transition-colors ${
                        onlyRecommended
                          ? "bg-tint-sage border-sage/60 text-sage"
                          : "bg-graphite border-ash text-stone hover:text-ivory hover:bg-charcoal"
                      }`}
                    >
                      {onlyRecommended ? "Recommended Only" : "Showing Recommended + Reserve"}
                    </button>
                  </div>

                  <div className="rounded border border-ash bg-graphite overflow-hidden max-h-[390px] overflow-y-auto">
                    <table className="w-full text-left text-xs tabular-nums">
                      <thead className="bg-charcoal text-stone sticky top-0 z-10">
                        <tr>
                          <th className="px-2.5 py-2">Fund</th>
                          <th className="px-2.5 py-2">Rank</th>
                          <th className="px-2.5 py-2">Candidate Site</th>
                          <th className="px-2.5 py-2">District</th>
                          <th className="px-2.5 py-2">Yield</th>
                          <th className="px-2.5 py-2 text-right">CapEx</th>
                        </tr>
                      </thead>
                      <tbody>
                        {filteredRankedSites.map((s) => {
                          const isSel = selectedSiteId === s.site_id;
                          return (
                            <tr
                              key={s.site_id}
                              onClick={() => handleSelectSite(s.site_id)}
                              className={`border-t border-ash/60 cursor-pointer transition-colors ${
                                isSel
                                  ? "bg-tint-gold"
                                  : "hover:bg-soft-charcoal"
                              }`}
                            >
                              <td className="px-2.5 py-2" onClick={(e) => e.stopPropagation()}>
                                <input
                                  type="checkbox"
                                  checked={checkedSites.has(s.site_id)}
                                  onChange={(e) => {
                                    const next = new Set(checkedSites);
                                    if (e.target.checked) next.add(s.site_id);
                                    else next.delete(s.site_id);
                                    setCheckedSites(next);
                                  }}
                                  className="accent-champagne"
                                />
                              </td>
                              <td className="px-2.5 py-2 font-mono text-stone">#{s.state_priority_rank}</td>
                              <td className="px-2.5 py-2">
                                <div className="font-medium text-ivory flex items-center gap-1.5">
                                  <span
                                    className={`h-2 w-2 rounded-full shrink-0 ${
                                      s.is_open ? "bg-sage" : "bg-muted-amber"
                                    }`}
                                  />
                                  <span className="truncate max-w-[240px]">{s.site_name}</span>
                                </div>
                              </td>
                              <td className="px-2.5 py-2 text-stone">{s.district_name}</td>
                              <td className="px-2.5 py-2 text-sage">
                                +{Math.round(s.marginal_sigma_kwh)} kWh/d
                              </td>
                              <td className="px-2.5 py-2 text-right font-semibold text-ivory">
                                ₹{s.spend_lakh.toFixed(1)} L
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* STEP 4: EXECUTE */}
          {step === 4 && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-base font-bold text-ivory flex items-center gap-2">
                    <Wrench className="h-4 w-4 text-gold-text" />
                    Step 4 — Site Rollout Execution & Replacement Log
                  </h2>
                  <p className="text-xs text-stone">
                    Click any site to inspect factors or advance milestones; mark infeasible sites “Cannot build” to pin a verified replacement on the zoomed district map.
                  </p>
                </div>
                {focusedDistrict && (
                  <button
                    type="button"
                    onClick={() => setFocusedDistrict(null)}
                    className="rounded border border-ash bg-graphite px-3 py-1.5 text-[11px] font-semibold text-ivory hover:bg-charcoal hover:text-gold-text"
                  >
                    Show All Districts
                  </button>
                )}
              </div>

              <div className="space-y-4">
                <WorkspaceDistrictMap
                  districtsGeo={districtsGeo}
                  chargersGeo={chargersGeo}
                  highwaysGeo={highwaysGeo}
                  focusedDistrict={focusedDistrict}
                  sites={workspaceSites}
                  selectedSiteId={selectedSiteId}
                  onSelectSite={handleSelectSite}
                  onSelectDistrict={(dName) => setFocusedDistrict(dName)}
                  heightClass="h-[520px]"
                />

                <div className="border border-ash rounded overflow-hidden bg-graphite divide-y divide-ash/70 max-h-[380px] overflow-y-auto">
                  {trackedSites
                    .filter((s) => !focusedDistrict || s.district_name === focusedDistrict)
                    .map((s) => {
                      const isSel = selectedSiteId === s.site_id;
                      return (
                        <div
                          key={s.site_id}
                          onClick={() => handleSelectSite(s.site_id)}
                          className={`px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs cursor-pointer transition-colors ${
                            isSel
                              ? "bg-tint-gold border-l-[3px] border-l-champagne"
                              : "hover:bg-charcoal/70"
                          }`}
                        >
                          <div>
                            <div className="font-semibold text-ivory flex items-center gap-2">
                              <span>{s.site_name}</span>
                              <span className="text-[10px] font-mono text-stone">({s.district_name})</span>
                            </div>
                            <div className="text-[11px] text-stone tabular-nums mt-0.5">
                              +{Math.round(s.marginal_kwh)} kWh/d · ₹{(s.cost_inr / 100000).toFixed(1)} L
                              {s.override && (
                                <span className="ml-2 text-muted-amber">
                                  · Replaced ({s.override.reason_category}: Δ{s.override.delta_served_kwh} kWh/d)
                                </span>
                              )}
                            </div>
                          </div>

                          <div className="flex items-center gap-2" onClick={(e) => e.stopPropagation()}>
                            {s.status === "Cannot build" ? (
                              <span className="rounded bg-tint-amber border border-muted-amber/50 px-2.5 py-1 font-semibold text-muted-amber">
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
                                  className="rounded bg-charcoal border border-ash px-2.5 py-1.5 text-xs text-ivory focus:border-champagne focus:outline-none"
                                >
                                  {SITE_STATUS_LIST.map((st) => (
                                    <option key={st} value={st} className="bg-rail text-ivory">
                                      {st}
                                    </option>
                                  ))}
                                </select>
                                <button
                                  type="button"
                                  onClick={() => setReplacingSite(s)}
                                  className="flex items-center gap-1 rounded border border-dusty-coral/60 bg-tint-coral px-2.5 py-1.5 text-xs font-semibold text-dusty-coral hover:opacity-90"
                                >
                                  <MapPin className="h-3.5 w-3.5" />
                                  <span>Cannot build</span>
                                </button>
                              </>
                            )}
                          </div>
                        </div>
                      );
                    })}
                </div>
              </div>
            </div>
          )}
        </main>
      </div>

      {/* Main-Dashboard-Style Site Explainability Sidebar */}
      <SiteExplainSidebar
        site={selectedRankedSite}
        tracked={selectedTrackedSite}
        isChecked={selectedRankedSite ? checkedSites.has(selectedRankedSite.site_id) : undefined}
        onToggleChecked={
          step === 3
            ? (sid) => {
                const next = new Set(checkedSites);
                if (next.has(sid)) next.delete(sid);
                else next.add(sid);
                setCheckedSites(next);
              }
            : undefined
        }
        onReplaceSite={(tr) => setReplacingSite(tr)}
        onClose={() => setSelectedSiteId(null)}
      />

      {pdfPropId !== null && <ProposalPdfModal proposalId={pdfPropId} onClose={() => setPdfPropId(null)} />}
      {replacingSite && (
        <PinReplaceModal
          site={replacingSite}
          districtsGeo={districtsGeo}
          chargersGeo={chargersGeo}
          highwaysGeo={highwaysGeo}
          sites={workspaceSites}
          onClose={() => setReplacingSite(null)}
          onSubmitted={loadWorkspace}
        />
      )}
    </div>
  );
};
