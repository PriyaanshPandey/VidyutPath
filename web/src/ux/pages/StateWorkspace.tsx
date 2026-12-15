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
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-md">
      <form
        onSubmit={handleSubmit}
        className="ux-fade-up w-full max-w-4xl rounded-2xl bg-[#1B1824] border border-white/15 p-5 space-y-4 shadow-2xl max-h-[92vh] overflow-y-auto"
      >
        <div className="flex items-start justify-between border-b border-white/15 pb-3">
          <div>
            <span className="text-[10.5px] font-bold uppercase tracking-wider text-amber-300">
              Cannot Build — Logged Replacement Pin & Spatial Check
            </span>
            <h3 className="text-lg font-extrabold text-[#F5F2EB] mt-0.5">
              Replace Site: {site.site_name} ({site.district_name})
            </h3>
            <p className="text-xs text-[#B8B1BE]">
              Drag the teal pin or click anywhere on the zoomed district map to test a replacement parcel.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close replacement modal"
            className="rounded-lg p-1.5 text-[#C4BDCA] hover:text-[#F5F2EB] hover:bg-white/10"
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
            <div className="grid grid-cols-2 gap-2.5 text-xs">
              <label className="block rounded-xl bg-[#16141A]/90 border border-white/10 px-3 py-2">
                <span className="text-[10.5px] font-semibold uppercase tracking-wider text-[#B8B1BE]">
                  Replacement Latitude
                </span>
                <input
                  type="number"
                  step="0.0001"
                  value={newLat}
                  onChange={(e) => setNewLat(Number(e.target.value))}
                  onBlur={() => void runCheck(newLat, newLon)}
                  className="mt-1 w-full bg-transparent text-sm font-bold text-[#F5F2EB] tabular-nums focus:outline-none"
                />
              </label>
              <label className="block rounded-xl bg-[#16141A]/90 border border-white/10 px-3 py-2">
                <span className="text-[10.5px] font-semibold uppercase tracking-wider text-[#B8B1BE]">
                  Replacement Longitude
                </span>
                <input
                  type="number"
                  step="0.0001"
                  value={newLon}
                  onChange={(e) => setNewLon(Number(e.target.value))}
                  onBlur={() => void runCheck(newLat, newLon)}
                  className="mt-1 w-full bg-transparent text-sm font-bold text-[#F5F2EB] tabular-nums focus:outline-none"
                />
              </label>
            </div>
          </div>

          {/* Right: Reason + Clean Telemetry Impact Verification */}
          <div className="lg:col-span-5 space-y-3">
            <div>
              <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#C4BDCA] mb-1">
                Infeasibility Reason
              </label>
              <select
                value={reasonCategory}
                onChange={(e) => setReasonCategory(e.target.value)}
                className="w-full rounded-xl bg-[#16141A] border border-white/15 px-3 py-2 text-xs font-medium text-[#F5F2EB]"
              >
                <option value="land">Land / ROW unavailable</option>
                <option value="grid">HT feeder / transformer infeasible</option>
                <option value="permission">Local authority NOC withheld</option>
                <option value="safety">Fire / traffic safety hazard</option>
                <option value="other">Other operational reason</option>
              </select>
            </div>

            <div>
              <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#C4BDCA] mb-1">
                Officer Justification Note *
              </label>
              <textarea
                required
                minLength={3}
                rows={3}
                value={reasonNote}
                onChange={(e) => setReasonNote(e.target.value)}
                placeholder="Document site inspection finding & municipal parcel ID..."
                className="w-full rounded-xl bg-[#16141A] border border-white/15 px-3 py-2 text-xs text-[#F5F2EB] placeholder:text-[#7E7886]"
              />
            </div>

            {check && (
              <div className="rounded-xl bg-[#16141A]/90 border border-teal-400/35 p-3.5 space-y-2.5 text-xs tabular-nums">
                <div className="flex items-center justify-between">
                  <span className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-[#5EEAD4]">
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
                    <span className="text-[10.5px] text-[#B8B1BE]">Evaluating...</span>
                  ) : (
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                        check.within_district
                          ? "bg-emerald-500/20 text-emerald-300"
                          : "bg-rose-500/20 text-rose-300"
                      }`}
                    >
                      {check.within_district ? "IN DISTRICT" : "OUTSIDE DISTRICT"}
                    </span>
                  )}
                </div>

                {/* Retained Yield Comparison Bar */}
                <div>
                  <div className="flex items-center justify-between text-[11px] mb-1">
                    <span className="text-[#C4BDCA]">Retained Served Demand</span>
                    <span
                      className={`font-bold ${
                        check.delta_served_kwh >= 0 ? "text-[#5EEAD4]" : "text-amber-300"
                      }`}
                    >
                      {estKwh} kWh/d ({check.delta_served_kwh >= 0 ? "+" : ""}
                      {check.delta_served_kwh} vs orig)
                    </span>
                  </div>
                  <div className="h-2 w-full rounded-full bg-white/10 overflow-hidden">
                    <div
                      className={`h-full rounded-full transition-all duration-300 ${
                        retentionPct >= 85 ? "bg-[#2DD4BF]" : "bg-[#FBBF24]"
                      }`}
                      style={{ width: `${Math.min(100, retentionPct)}%` }}
                    />
                  </div>
                </div>

                <div className="grid grid-cols-3 gap-2 pt-1 text-center">
                  <div className="rounded-lg bg-white/[0.04] p-2">
                    <div className="text-[10px] text-[#B8B1BE]">Move Shift</div>
                    <div className="text-xs font-bold text-[#F5F2EB] mt-0.5">{check.shift_km} km</div>
                  </div>
                  <div className="rounded-lg bg-white/[0.04] p-2">
                    <div className="text-[10px] text-[#B8B1BE]">Highway Snap</div>
                    <div className="text-xs font-bold text-[#F5F2EB] mt-0.5">
                      {fmtDistM(check.snap_to_road_m)}
                    </div>
                  </div>
                  <div className="rounded-lg bg-white/[0.04] p-2">
                    <div className="text-[10px] text-[#B8B1BE]">Nearest Charger</div>
                    <div className="text-xs font-bold text-[#F5F2EB] mt-0.5">
                      {fmtDistM(check.min_spacing_m)}
                    </div>
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>

        <div className="flex items-center justify-end gap-2 pt-2 border-t border-white/10">
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl px-4 py-2 text-xs font-medium text-[#C4BDCA] hover:text-[#F5F2EB]"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={submitting || !reasonNote.trim()}
            className="rounded-xl bg-amber-400 px-4 py-2 text-xs font-bold text-[#16141A] hover:bg-amber-300 disabled:opacity-50"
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
        needed_ac: Number(f.properties?.needed_ac_units ?? 0),
        needed_dc: Number(f.properties?.needed_dc_units ?? 0),
        cost_cr: Number(f.properties?.cost_to_close_inr_cr ?? 0),
      }))
      .sort((a, b) => b.gap_pct - a.gap_pct);
  }, [districtsGeo]);

  const focusedDistrictRow = useMemo(() => {
    if (!focusedDistrict) return null;
    const norm = focusedDistrict.trim().toLowerCase();
    return distList.find((d) => d.name.trim().toLowerCase() === norm) ?? null;
  }, [distList, focusedDistrict]);

  const scopeNeedStats = useMemo(() => {
    const targetRows =
      scopeMode === "SELECTED_DISTRICTS" && selectedProposalDists.length > 0
        ? distList.filter((d) => selectedProposalDists.includes(d.name))
        : distList;
    const ac = targetRows.reduce((acc, r) => acc + r.needed_ac, 0);
    const dc = targetRows.reduce((acc, r) => acc + r.needed_dc, 0);
    const cost = targetRows.reduce((acc, r) => acc + r.cost_cr, 0);
    return {
      ac: ac || (planBundle?.options.full_need_ac_units ?? summary?.cost_to_close.needed_ac_units ?? 0),
      dc: dc || (planBundle?.options.full_need_dc_units ?? summary?.cost_to_close.needed_dc_units ?? 0),
      cost: cost > 0 ? cost : (summary?.cost_to_close.total_inr_cr ?? 0),
      count: targetRows.length || distList.length,
    };
  }, [distList, scopeMode, selectedProposalDists, planBundle, summary]);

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
      return "bg-emerald-500/20 border-emerald-400/40 text-emerald-300";
    }
    if (st === "SUBMITTED") return "bg-sky-500/20 border-sky-400/40 text-sky-300";
    if (st === "RETURNED") return "bg-rose-500/20 border-rose-400/40 text-rose-300";
    return "bg-amber-500/20 border-amber-400/40 text-amber-300";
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
      className={`min-h-screen bg-[#0E1217] text-[#E6EDF3] flex flex-col transition-[padding] duration-200 ${
        selectedRankedSite ? "lg:pr-[374px]" : ""
      }`}
    >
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

        <div className="flex flex-wrap items-center gap-2.5 text-xs tabular-nums">
          <div className="flex items-center gap-2 rounded-xl bg-[#0E1217] border border-white/15 px-3 py-1.5">
            <span className="text-[#8B98A5]">Asked:</span>
            <strong className="text-[#F5F2EB]">
              {askedCrDisplay > 0 ? fmtCrore(askedCrDisplay) : "Not submitted"}
            </strong>
          </div>
          <div className="flex items-center gap-2 rounded-xl bg-[#0E1217] border border-teal-400/35 px-3 py-1.5">
            <span className="text-[#8B98A5]">Sanctioned:</span>
            <strong className="text-[#5EEAD4]">{fmtCrore(allocatedCr)}</strong>
            {askedCrDisplay > 0 && (
              <span className="rounded bg-teal-500/20 px-1.5 py-0.5 text-[10px] font-bold text-teal-200">
                {fundedPct}%
              </span>
            )}
          </div>
          <div className={`rounded-xl border px-2.5 py-1.5 text-[11px] font-bold ${statusPillCls(proposal?.status)}`}>
            {proposal ? `${proposal.status}${proposal.reference_no ? ` · ${proposal.reference_no}` : ""}` : "NO PROPOSAL"}
          </div>
          <Link to="/help" className="text-[#8B98A5] hover:text-[#E6EDF3] ml-1">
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

      <div className="flex-1 grid grid-cols-1 lg:grid-cols-12 gap-5 p-5 max-w-[1600px] w-full mx-auto">
        {/* Left Stepper */}
        <aside className="lg:col-span-2 space-y-2">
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
        <main className="lg:col-span-10 min-w-0 ux-panel rounded-2xl p-5 space-y-5">
          {/* STEP 1: ASSESS */}
          {step === 1 && summary && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2.5">
                  <h2 className="text-base font-bold">
                    Step 1 —{" "}
                    {focusedDistrictRow
                      ? `${focusedDistrictRow.name} District Assessment`
                      : "State & District Disparity Assessment"}
                  </h2>
                  {focusedDistrictRow && (
                    <button
                      type="button"
                      onClick={() => setFocusedDistrict(null)}
                      className="rounded-full border border-teal-400/40 bg-teal-500/15 px-3 py-0.5 text-[11px] font-semibold text-[#5EEAD4] hover:bg-teal-500/25"
                    >
                      Viewing {focusedDistrictRow.name} · Reset to Full State
                    </button>
                  )}
                </div>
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
                    <span>{focusedDistrictRow ? `${focusedDistrictRow.name} EVs` : "Active EVs"}</span>
                    <MetricInfoButton
                      spec={{
                        title: "Active EV Fleet",
                        summary: "Registered EVs across 2W, 3W, 4W & HD classes.",
                        formula: "Valid VAHAN & State RTO Stock",
                      }}
                    />
                  </div>
                  <div className="text-lg font-bold mt-1">
                    {fmtCompact(focusedDistrictRow ? focusedDistrictRow.evs : summary.evs)}
                  </div>
                </div>
                <div className="rounded-xl bg-[#0E1217] border border-white/10 p-3">
                  <div className="flex justify-between text-[11px] text-[#8B98A5]">
                    <span>Existing Chargers</span>
                    <MetricInfoButton
                      spec={{
                        title: "Existing Chargers",
                        summary: "Operational public stations in registry.",
                        formula: "AC Slow + AC Fast + DC Fast + DC Ultra",
                      }}
                    />
                  </div>
                  <div className="text-lg font-bold mt-1">
                    {focusedDistrictRow ? focusedDistrictRow.chargers : summary.existing_chargers}
                  </div>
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
                  <div className="text-lg font-bold text-amber-300 mt-1">
                    {(focusedDistrictRow ? focusedDistrictRow.gap_pct : summary.gap_pct).toFixed(1)}%
                  </div>
                </div>
                <div className="rounded-xl bg-[#0E1217] border border-teal-400/30 p-3">
                  <div className="flex justify-between text-[11px] text-[#8B98A5]">
                    <span>Cost to Close (0% Gap)</span>
                    <MetricInfoButton
                      spec={{
                        title: "Full Zero-Disparity Need",
                        summary: "Chargers and CapEx needed to eliminate 100% capacity deficit in this scope.",
                        formula: "(AC × Unit Cost + DC × Unit Cost) × 1.22",
                      }}
                    />
                  </div>
                  <div className="text-lg font-bold text-[#2DD4BF] mt-1">
                    {fmtCrore(
                      focusedDistrictRow ? focusedDistrictRow.cost_cr : summary.cost_to_close.total_inr_cr,
                    )}
                  </div>
                  <div className="text-[10.5px] text-[#B8B1BE] mt-0.5">
                    Need:{" "}
                    {(focusedDistrictRow
                      ? focusedDistrictRow.needed_ac
                      : (planBundle?.options.full_need_ac_units ?? summary.cost_to_close.needed_ac_units)
                    ).toLocaleString("en-IN")}{" "}
                    AC ·{" "}
                    {(focusedDistrictRow
                      ? focusedDistrictRow.needed_dc
                      : (planBundle?.options.full_need_dc_units ?? summary.cost_to_close.needed_dc_units)
                    ).toLocaleString("en-IN")}{" "}
                    DC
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
                <div className="rounded-xl border border-white/10 overflow-hidden">
                  <div className="max-h-72 overflow-y-auto">
                    <table className="w-full text-left text-xs tabular-nums">
                      <thead className="bg-[#0E1217] text-[#8B98A5] sticky top-0">
                        <tr>
                          <th className="px-3 py-2">District</th>
                          <th className="px-3 py-2">Active EVs</th>
                          <th className="px-3 py-2">Existing</th>
                          <th className="px-3 py-2">Chargers Needed</th>
                          <th className="px-3 py-2">Gap %</th>
                          <th className="px-3 py-2 text-right">Full Cost</th>
                        </tr>
                      </thead>
                      <tbody>
                        {distList.map((d) => {
                          const isFoc = focusedDistrict === d.name;
                          return (
                            <tr
                              key={d.code}
                              onClick={() => setFocusedDistrict(isFoc ? null : d.name)}
                              className={`border-t border-white/5 cursor-pointer transition-colors ${
                                isFoc ? "bg-teal-500/15" : "hover:bg-white/[0.04]"
                              }`}
                            >
                              <td className="px-3 py-2 font-medium text-[#F5F2EB]">{d.name}</td>
                              <td className="px-3 py-2">{fmtCompact(d.evs)}</td>
                              <td className="px-3 py-2">{d.chargers}</td>
                              <td className="px-3 py-2 text-[#C4BDCA]">
                                {d.needed_ac.toLocaleString("en-IN")} AC · {d.needed_dc.toLocaleString("en-IN")} DC
                              </td>
                              <td className="px-3 py-2 text-amber-300">{d.gap_pct.toFixed(1)}%</td>
                              <td className="px-3 py-2 text-right text-[#2DD4BF]">{fmtCrore(d.cost_cr)}</td>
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
                  <h2 className="text-base font-bold">Step 2 — Proposals, Funding Tracker & Submissions</h2>
                  <p className="text-xs text-[#8B98A5]">
                    Create new investment proposals, track historical submissions, and compare Requested vs Sanctioned ₹ Cr.
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={startFreshProposal}
                    className="flex items-center gap-1.5 rounded-lg bg-[#2DD4BF] px-3.5 py-1.5 text-xs font-bold text-[#0E1217] hover:bg-teal-300"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    <span>Create New Proposal</span>
                  </button>
                  {proposal?.id && (
                    <button
                      type="button"
                      onClick={() => setPdfPropId(proposal.id)}
                      className="flex items-center gap-1.5 rounded-lg border border-teal-400/40 bg-teal-500/15 px-3 py-1.5 text-xs font-semibold text-teal-200 hover:bg-teal-500/25"
                    >
                      <FileText className="h-3.5 w-3.5" />
                      <span>Latest A4 PDF</span>
                    </button>
                  )}
                </div>
              </div>

              {/* Asked vs Sanctioned Funding Overview */}
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs tabular-nums">
                <div className="rounded-xl bg-[#0E1217] border border-white/10 p-3">
                  <div className="text-[11px] uppercase tracking-wider text-[#8B98A5]">Model Full Gap Cost</div>
                  <div className="text-lg font-extrabold text-[#F5F2EB] mt-1">
                    {fmtCrore(summary?.cost_to_close.total_inr_cr ?? 0)}
                  </div>
                </div>
                <div className="rounded-xl bg-[#0E1217] border border-white/10 p-3">
                  <div className="text-[11px] uppercase tracking-wider text-[#8B98A5]">Latest Proposal Asked</div>
                  <div className="text-lg font-extrabold text-amber-300 mt-1">
                    {askedCrDisplay > 0 ? fmtCrore(askedCrDisplay) : "₹0.0 Cr"}
                  </div>
                </div>
                <div className="rounded-xl bg-[#0E1217] border border-teal-400/30 p-3">
                  <div className="text-[11px] uppercase tracking-wider text-[#8B98A5]">Central Grant Got</div>
                  <div className="flex items-baseline gap-2 mt-1">
                    <span className="text-lg font-extrabold text-[#5EEAD4]">{fmtCrore(allocatedCr)}</span>
                    {askedCrDisplay > 0 && (
                      <span className="text-[11px] text-[#B8B1BE]">({fundedPct}% of ask)</span>
                    )}
                  </div>
                </div>
              </div>

              {/* All Proposals History & Statuses */}
              {proposals.length > 0 && (
                <div className="rounded-xl border border-white/10 bg-[#0E1217]/75 overflow-hidden">
                  <div className="px-3.5 py-2.5 border-b border-white/10 flex items-center justify-between text-xs">
                    <span className="font-bold text-[#F5F2EB]">
                      Proposal History & Live Status ({proposals.length})
                    </span>
                    <span className="text-[11px] text-[#8B98A5]">Newest first</span>
                  </div>
                  <div className="divide-y divide-white/5 max-h-64 overflow-y-auto">
                    {proposals.map((p) => (
                      <div
                        key={p.id}
                        className="p-3.5 flex flex-wrap items-center justify-between gap-3 text-xs"
                      >
                        <div className="space-y-1 min-w-0">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-bold text-[#F5F2EB]">
                              {p.reference_no || `Draft Proposal #${p.id}`}
                            </span>
                            <span className="rounded bg-white/10 px-1.5 py-0.5 text-[10px] font-mono text-[#B8B1BE]">
                              v{p.version}
                            </span>
                            <span className={`rounded-full border px-2 py-0.5 text-[10px] font-bold ${statusPillCls(p.status)}`}>
                              {p.status}
                            </span>
                          </div>
                          <div className="text-[11px] text-[#8B98A5] tabular-nums">
                            Asked: <strong className="text-[#F5F2EB]">{fmtCrore(p.ask_inr_cr)}</strong> ·
                            Sanctioned: <strong className="text-[#5EEAD4]">{fmtCrore(p.allocated_inr_cr)}</strong> ·
                            Scope: {p.scope_mode === "ALL_DISTRICTS" ? "All Districts" : `${p.selected_districts.length} Districts`}
                          </div>
                          {p.review_comment && (
                            <div className="text-[11px] text-amber-200">
                              Central Note: {p.review_comment}
                            </div>
                          )}
                        </div>

                        <div className="flex flex-wrap items-center gap-2 shrink-0">
                          <button
                            type="button"
                            onClick={() => setPdfPropId(p.id)}
                            className="inline-flex items-center gap-1 rounded-lg border border-white/15 px-2.5 py-1 text-[11px] font-medium text-[#E6EDF3] hover:bg-white/10"
                          >
                            <FileText className="h-3 w-3 text-[#2DD4BF]" />
                            <span>A4 PDF</span>
                          </button>
                          {p.status === "SUBMITTED" && (
                            <button
                              type="button"
                              onClick={async () => {
                                await uxApi.withdrawProposal(p.id);
                                await loadWorkspace();
                              }}
                              className="inline-flex items-center gap-1 rounded-lg border border-amber-400/40 bg-amber-500/10 px-2.5 py-1 text-[11px] font-medium text-amber-200 hover:bg-amber-500/20"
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
                              className="inline-flex items-center gap-1 rounded-lg bg-teal-500/20 border border-teal-400/40 px-2.5 py-1 text-[11px] font-semibold text-teal-200 hover:bg-teal-500/30"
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
                <div className="rounded-xl border border-teal-400/30 bg-[#0E1217]/90 p-4 space-y-3.5 text-xs">
                  <div className="flex items-center justify-between border-b border-white/10 pb-2">
                    <span className="font-bold text-[#5EEAD4]">
                      {proposal && ["DRAFT", "RETURNED"].includes(proposal.status) && !creatingNewProposal
                        ? `Editing Active ${proposal.status} (${proposal.reference_no || `v${proposal.version}`})`
                        : "New Investment Proposal"}
                    </span>
                    {creatingNewProposal && proposals.length > 0 && (
                      <button
                        type="button"
                        onClick={() => setCreatingNewProposal(false)}
                        className="text-[11px] text-[#8B98A5] hover:text-white"
                      >
                        Cancel
                      </button>
                    )}
                  </div>
                  <div className="rounded-lg bg-[#151B22] border border-teal-400/25 px-3 py-2 text-xs tabular-nums flex flex-wrap items-center justify-between gap-2">
                    <span className="text-[#C4BDCA]">
                      Zero-Disparity Scope ({scopeNeedStats.count} districts):{" "}
                      <strong className="text-[#5EEAD4]">
                        {scopeNeedStats.ac.toLocaleString("en-IN")} AC + {scopeNeedStats.dc.toLocaleString("en-IN")} DC chargers
                      </strong>
                    </span>
                    <span className="font-bold text-[#F5F2EB]">Est. Full Cost: {fmtCrore(scopeNeedStats.cost)}</span>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <label className="block">
                      <span className="text-[#8B98A5]">Scope Coverage</span>
                      <select
                        value={scopeMode}
                        onChange={(e) => setScopeMode(e.target.value as "ALL_DISTRICTS" | "SELECTED_DISTRICTS")}
                        className="mt-1 w-full rounded-lg bg-[#151B22] border border-white/15 px-3 py-2 text-[#E6EDF3]"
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
                        className="mt-1 w-full rounded-lg bg-[#151B22] border border-white/15 px-3 py-2 font-semibold text-[#2DD4BF] tabular-nums"
                      />
                    </label>
                  </div>

                  {scopeMode === "SELECTED_DISTRICTS" && (
                    <div className="rounded-lg bg-[#151B22] border border-white/10 p-3 max-h-36 overflow-y-auto grid grid-cols-2 sm:grid-cols-3 gap-1.5">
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
                      className="mt-1 w-full rounded-lg bg-[#151B22] border border-white/15 px-3 py-2 text-[#E6EDF3]"
                    />
                  </label>

                  <label className="block">
                    <span className="text-[#8B98A5]">Assumptions & DISCOM Readiness Notes</span>
                    <input
                      type="text"
                      value={assumptions}
                      onChange={(e) => setAssumptions(e.target.value)}
                      className="mt-1 w-full rounded-lg bg-[#151B22] border border-white/15 px-3 py-2 text-[#E6EDF3]"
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
                      <span>Save Draft</span>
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
                  <h2 className="text-base font-bold">Step 3 — Grant-Filtered Districts & Priority Sites</h2>
                  <p className="text-xs text-[#8B98A5]">
                    {planBundle.options.has_allocation ? (
                      <>
                        Central Grant <strong className="text-[#5EEAD4]">{fmtCrore(allocatedCr)}</strong> → auto-selected top{" "}
                        <strong className="text-[#F5F2EB]">{planBundle.options.funded_sites_count ?? checkedSites.size}</strong> highest-yield sites (
                        <strong className="text-[#5EEAD4]">{fmtCrore(planBundle.options.funded_spend_inr_cr ?? 0)}</strong> used across districts).
                      </>
                    ) : (
                      <>
                        Tick districts and candidate sites to fund within {fmtCrore(allocatedCr)} allocation.
                      </>
                    )}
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

              {/* District Selection Strip */}
              <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5 max-h-48 overflow-y-auto pr-1">
                {planBundle.options.ranked_districts.map((d) => {
                  const isFocused = focusedDistrict === d.district_name;
                  return (
                    <div
                      key={d.city_id}
                      onClick={() => setFocusedDistrict(isFocused ? null : d.district_name)}
                      className={`flex items-center justify-between rounded-xl border p-2.5 text-xs cursor-pointer transition-all ${
                        isFocused
                          ? "bg-teal-500/15 border-[#2DD4BF]"
                          : "bg-[#0E1217] border-white/10 hover:border-white/25"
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
                          className="accent-[#2DD4BF] shrink-0"
                        />
                        <div className="min-w-0">
                          <div className="font-semibold text-[#E6EDF3] truncate">{d.district_name}</div>
                          <div className="text-[10.5px] text-[#8B98A5] tabular-nums">
                            {d.open_sites} recommended · +{fmtEnergy(d.added_kwh_day)}
                          </div>
                        </div>
                      </div>
                      <span className="font-bold text-[#2DD4BF] tabular-nums shrink-0 ml-2">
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
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => setFocusedDistrict(null)}
                        className={`rounded-full px-2.5 py-1 text-[11px] font-medium border ${
                          !focusedDistrict
                            ? "bg-teal-500/20 border-[#2DD4BF] text-[#5EEAD4]"
                            : "bg-[#0E1217] border-white/15 text-[#B8B1BE] hover:text-white"
                        }`}
                      >
                        All Districts
                      </button>
                      {focusedDistrict && (
                        <span className="rounded-full bg-white/[0.08] px-2.5 py-1 text-[11px] font-semibold text-[#F5F2EB]">
                          {focusedDistrict} ({filteredRankedSites.length})
                        </span>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={() => setOnlyRecommended((v) => !v)}
                      className={`rounded-full px-2.5 py-1 text-[11px] font-medium border transition-colors ${
                        onlyRecommended
                          ? "bg-emerald-500/20 border-emerald-400/50 text-emerald-300"
                          : "bg-[#0E1217] border-white/15 text-[#B8B1BE] hover:text-white"
                      }`}
                    >
                      {onlyRecommended ? "Recommended Only" : "Showing Recommended + Reserve"}
                    </button>
                  </div>

                  <div className="rounded-xl border border-white/10 overflow-hidden max-h-[390px] overflow-y-auto">
                    <table className="w-full text-left text-xs tabular-nums">
                      <thead className="bg-[#0E1217] text-[#8B98A5] sticky top-0 z-10">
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
                              className={`border-t border-white/5 cursor-pointer transition-colors ${
                                isSel
                                  ? "bg-teal-500/15"
                                  : "hover:bg-white/[0.04]"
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
                                  className="accent-[#2DD4BF]"
                                />
                              </td>
                              <td className="px-2.5 py-2 font-mono text-[#B8B1BE]">#{s.state_priority_rank}</td>
                              <td className="px-2.5 py-2">
                                <div className="font-medium text-[#F5F2EB] flex items-center gap-1.5">
                                  <span
                                    className={`shrink-0 ${
                                      isSel
                                        ? "h-2.5 w-2.5 rounded-full bg-[#FACC15] border border-[#16141A] ring-1 ring-[#FACC15]"
                                        : s.is_open
                                          ? "h-2.5 w-2.5 rounded-full bg-[#10B981] border border-white"
                                          : "h-2 w-2 rotate-45 bg-[#4338CA] border border-[#E0E7FF]"
                                    }`}
                                  />
                                  <span className="truncate max-w-[240px]">{s.site_name}</span>
                                </div>
                              </td>
                              <td className="px-2.5 py-2 text-[#B8B1BE]">{s.district_name}</td>
                              <td className="px-2.5 py-2 text-[#5EEAD4]">
                                +{Math.round(s.marginal_sigma_kwh)} kWh/d
                              </td>
                              <td className="px-2.5 py-2 text-right font-semibold">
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
                  <h2 className="text-base font-bold flex items-center gap-2">
                    <Wrench className="h-4 w-4 text-[#2DD4BF]" />
                    Step 4 — Site Rollout Execution & Replacement Log
                  </h2>
                  <p className="text-xs text-[#8B98A5]">
                    Click any site to inspect factors or advance milestones; mark infeasible sites “Cannot build” to pin a verified replacement on the zoomed district map.
                  </p>
                </div>
                {focusedDistrict && (
                  <button
                    type="button"
                    onClick={() => setFocusedDistrict(null)}
                    className="rounded-full border border-white/15 bg-[#0E1217] px-3 py-1 text-[11px] font-medium text-[#D8D3DE] hover:border-teal-400/40"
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

                <div className="space-y-2.5 max-h-[380px] overflow-y-auto pr-1">
                  {trackedSites
                    .filter((s) => !focusedDistrict || s.district_name === focusedDistrict)
                    .map((s) => {
                      const isSel = selectedSiteId === s.site_id;
                      return (
                        <div
                          key={s.site_id}
                          onClick={() => handleSelectSite(s.site_id)}
                          className={`rounded-xl border p-3.5 flex flex-wrap items-center justify-between gap-3 text-xs cursor-pointer transition-colors ${
                            isSel
                              ? "bg-teal-500/15 border-[#2DD4BF]"
                              : "bg-[#0E1217] border-white/10 hover:border-white/25"
                          }`}
                        >
                          <div>
                            <div className="font-semibold text-[#F5F2EB] flex items-center gap-2">
                              <span>{s.site_name}</span>
                              <span className="text-[10px] font-mono text-[#B8B1BE]">({s.district_name})</span>
                            </div>
                            <div className="text-[11px] text-[#B8B1BE] tabular-nums mt-0.5">
                              +{Math.round(s.marginal_kwh)} kWh/d · ₹{(s.cost_inr / 100000).toFixed(1)} L
                              {s.override && (
                                <span className="ml-2 text-amber-300">
                                  · Replaced ({s.override.reason_category}: Δ{s.override.delta_served_kwh} kWh/d)
                                </span>
                              )}
                            </div>
                          </div>

                          <div className="flex items-center gap-2" onClick={(e) => e.stopPropagation()}>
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
