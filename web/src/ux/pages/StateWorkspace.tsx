import React, { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ClipboardList,
  FileText,
  Lock,
  Move,
  Plus,
  RotateCcw,
  Save,
  Search,
  Send,
  ShieldAlert,
} from "lucide-react";
import { uxApi } from "../api";
import { useAuth } from "../AuthContext";
import { MetricInfoButton } from "../components/MetricInfoButton";
import { ProposalPdfModal } from "../components/ProposalPdfModal";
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

type StageId = "proposal" | "sites";

const SITE_STATUS_LIST: SiteStatus[] = [
  "Planned",
  "Site verified",
  "Under installation",
  "Completed",
];

function statusPillCls(st?: string): string {
  if (st === "ALLOCATED" || st === "PLAN_CONFIRMED" || st === "COMPLETED" || st === "IN_EXECUTION") {
    return "bg-emerald-500/20 border-emerald-400/40 text-emerald-300";
  }
  if (st === "SUBMITTED") return "bg-sky-500/20 border-sky-400/40 text-sky-300";
  if (st === "RETURNED") return "bg-rose-500/20 border-rose-400/40 text-rose-300";
  return "bg-amber-500/20 border-amber-400/40 text-amber-300";
}

export const StateWorkspace: React.FC = () => {
  const { code } = useParams<{ code: string }>();
  const { user, loading: authLoading } = useAuth();

  const [stage, setStage] = useState<StageId>("proposal");
  const initialAutoSwitchedRef = useRef(false);

  const [summary, setSummary] = useState<UxSummary | null>(null);
  const [districtsGeo, setDistrictsGeo] = useState<GeoJSON.FeatureCollection | null>(null);
  const [chargersGeo, setChargersGeo] = useState<GeoJSON.FeatureCollection | null>(null);
  const [highwaysGeo, setHighwaysGeo] = useState<GeoJSON.FeatureCollection | null>(null);
  const [planBundle, setPlanBundle] = useState<StatePlanBundle | null>(null);
  const [trackedSites, setTrackedSites] = useState<TrackedSite[]>([]);
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  // District & site map focus
  const [focusedDistrict, setFocusedDistrict] = useState<string | null>(null);
  const [selectedSiteId, setSelectedSiteId] = useState<string | null>(null);
  const [onlyIncludedSites, setOnlyIncludedSites] = useState<boolean>(false);
  const [siteQuery, setSiteQuery] = useState<string>("");

  // Inline Map Relocate state (no separate cramped modal!)
  const [relocateSite, setRelocateSite] = useState<RankedSiteOption | null>(null);
  const [relocateLat, setRelocateLat] = useState<number>(0);
  const [relocateLon, setRelocateLon] = useState<number>(0);
  const [relocateReason, setRelocateReason] = useState<string>("land");
  const [relocateNote, setRelocateNote] = useState<string>("Adjusted location on state map");
  const [relocateCheck, setRelocateCheck] = useState<OverrideCheckResult | null>(null);
  const [checkingRelocate, setCheckingRelocate] = useState<boolean>(false);
  const [savingRelocate, setSavingRelocate] = useState<boolean>(false);

  // Stage 1: Proposal form
  const [creatingNewProposal, setCreatingNewProposal] = useState<boolean>(false);
  const [scopeMode, setScopeMode] = useState<"ALL_DISTRICTS" | "SELECTED_DISTRICTS">("ALL_DISTRICTS");
  const [selectedProposalDists, setSelectedProposalDists] = useState<string[]>([]);
  const [customAskEnabled, setCustomAskEnabled] = useState<boolean>(false);
  const [askCr, setAskCr] = useState<number>(100);
  const [narrative, setNarrative] = useState("");
  const [assumptions, setAssumptions] = useState(
    "Standard PM E-DRIVE 30kW/60kW DC & feeder readiness within 500m.",
  );
  const [showAssumptions, setShowAssumptions] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [savingProp, setSavingProp] = useState(false);
  const [pdfPropId, setPdfPropId] = useState<number | null>(null);

  // Stage 2: Budget-fitted site selection
  const [checkedSites, setCheckedSites] = useState<Set<string>>(new Set());
  const [confirmingPlan, setConfirmingPlan] = useState(false);

  const mapSectionRef = useRef<HTMLDivElement | null>(null);

  const showToast = (msg: string) => {
    setToast(msg);
    window.setTimeout(() => setToast(null), 3500);
  };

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
          `Statewide EV charging rollout for ${sRes.name} covering all district deficits to reach zero charging disparity.`,
        );
      }

      if (spRes.selected_site_ids.length > 0) {
        setCheckedSites(new Set(spRes.selected_site_ids));
      } else {
        setCheckedSites(
          new Set(spRes.options.ranked_sites.filter((s) => s.is_open).map((s) => s.site_id)),
        );
      }

      // If Central has already sanctioned funds, land directly on Sanctioned Sites & Map once
      if (!initialAutoSwitchedRef.current) {
        initialAutoSwitchedRef.current = true;
        if (spRes.allocated_inr_cr > 0) {
          setStage("sites");
        }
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
  const hasAllocation =
    allocatedCr > 0 ||
    Boolean(
      proposal && ["ALLOCATED", "PLAN_CONFIRMED", "IN_EXECUTION", "COMPLETED"].includes(proposal.status),
    );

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
        : scopeMode === "SELECTED_DISTRICTS"
          ? []
          : distList;
    const ac = targetRows.reduce((acc, r) => acc + r.needed_ac, 0);
    const dc = targetRows.reduce((acc, r) => acc + r.needed_dc, 0);
    const cost = Math.round(targetRows.reduce((acc, r) => acc + r.cost_cr, 0) * 100) / 100;
    return {
      ac:
        scopeMode === "ALL_DISTRICTS"
          ? ac || (planBundle?.options.full_need_ac_units ?? summary?.cost_to_close.needed_ac_units ?? 0)
          : ac,
      dc:
        scopeMode === "ALL_DISTRICTS"
          ? dc || (planBundle?.options.full_need_dc_units ?? summary?.cost_to_close.needed_dc_units ?? 0)
          : dc,
      cost:
        scopeMode === "ALL_DISTRICTS"
          ? cost > 0
            ? cost
            : (summary?.cost_to_close.total_inr_cr ?? 0)
          : cost,
      count: targetRows.length,
    };
  }, [distList, scopeMode, selectedProposalDists, planBundle, summary]);

  // Keep Ask synced automatically to exact zero-disparity cost unless officer explicitly toggles manual override
  useEffect(() => {
    if (!customAskEnabled && scopeNeedStats.cost > 0) {
      setAskCr(Math.round(scopeNeedStats.cost * 10) / 10);
    }
  }, [customAskEnabled, scopeNeedStats.cost]);

  // Stage 2 metrics computed live from checkedSites
  const rankedSites = planBundle?.options.ranked_sites ?? [];
  const selectionTotals = useMemo(() => {
    let spendInr = 0;
    let kwhDay = 0;
    let count = 0;
    for (const s of rankedSites) {
      if (checkedSites.has(s.site_id)) {
        spendInr += s.spend_inr;
        kwhDay += s.marginal_sigma_kwh;
        count += 1;
      }
    }
    const spendCr = Math.round((spendInr / 1e7) * 100) / 100;
    const remainingCr = Math.round((allocatedCr - spendCr) * 100) / 100;
    const overBudget = allocatedCr > 0 && spendCr > allocatedCr + 0.02;
    return { spendCr, remainingCr, kwhDay, count, overBudget };
  }, [rankedSites, checkedSites, allocatedCr]);

  const workspaceSites = useMemo<WorkspaceSitePoint[]>(
    () => toWorkspacePoints(rankedSites, trackedSites, checkedSites),
    [rankedSites, trackedSites, checkedSites],
  );

  const selectedRankedSite = useMemo<RankedSiteOption | null>(() => {
    if (!selectedSiteId) return null;
    return rankedSites.find((s) => s.site_id === selectedSiteId) ?? null;
  }, [selectedSiteId, rankedSites]);

  const selectedTrackedSite = useMemo<TrackedSite | null>(() => {
    if (!selectedSiteId) return null;
    return trackedSites.find((t) => t.site_id === selectedSiteId) ?? null;
  }, [selectedSiteId, trackedSites]);

  const trackedById = useMemo(() => {
    const m = new Map<string, TrackedSite>();
    for (const t of trackedSites) m.set(t.site_id, t);
    return m;
  }, [trackedSites]);

  const filteredRankedSites = useMemo(() => {
    const q = siteQuery.trim().toLowerCase();
    return rankedSites.filter((s) => {
      if (focusedDistrict && s.district_name !== focusedDistrict) return false;
      if (onlyIncludedSites && !checkedSites.has(s.site_id)) return false;
      if (
        q &&
        !s.site_name.toLowerCase().includes(q) &&
        !s.district_name.toLowerCase().includes(q)
      ) {
        return false;
      }
      return true;
    });
  }, [rankedSites, focusedDistrict, onlyIncludedSites, checkedSites, siteQuery]);

  // District chips for Stage 2 quick navigation
  const fundedDistrictChips = useMemo(() => {
    const byDist = new Map<string, { name: string; count: number; spendCr: number }>();
    for (const s of rankedSites) {
      if (!checkedSites.has(s.site_id)) continue;
      const prev = byDist.get(s.district_name) ?? { name: s.district_name, count: 0, spendCr: 0 };
      prev.count += 1;
      prev.spendCr += s.spend_lakh / 100;
      byDist.set(s.district_name, prev);
    }
    return Array.from(byDist.values()).sort((a, b) => b.spendCr - a.spendCr);
  }, [rankedSites, checkedSites]);

  // Relocate check helper
  const runRelocateCheck = async (site: RankedSiteOption, lat: number, lon: number) => {
    setCheckingRelocate(true);
    try {
      const origLat = site.orig_lat ?? site.lat;
      const origLon = site.orig_lon ?? site.lon;
      const res = await uxApi.checkSiteOverride({
        state_code: site.state_code,
        city_id: site.city_id,
        district_name: site.district_name,
        original_site_id: site.site_id,
        new_lat: lat,
        new_lon: lon,
        orig_lat: origLat,
        orig_lon: origLon,
        orig_marginal_kwh: site.marginal_sigma_kwh,
      });
      setRelocateCheck(res);
    } finally {
      setCheckingRelocate(false);
    }
  };

  const handleStartRelocate = (site: RankedSiteOption) => {
    setSelectedSiteId(site.site_id);
    setFocusedDistrict(site.district_name);
    setRelocateSite(site);
    setRelocateLat(site.lat);
    setRelocateLon(site.lon);
    setRelocateReason(site.relocate_reason ?? "land");
    setRelocateNote(site.relocate_note ?? "Adjusted location on state map");
    void runRelocateCheck(site, site.lat, site.lon);
    mapSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  };

  const handleMovePin = (lat: number, lon: number) => {
    if (!relocateSite) return;
    setRelocateLat(lat);
    setRelocateLon(lon);
    void runRelocateCheck(relocateSite, lat, lon);
  };

  const handleSaveRelocate = async () => {
    if (!relocateSite) return;
    setSavingRelocate(true);
    try {
      await uxApi.submitSiteOverride(relocateSite.site_id, {
        state_code: relocateSite.state_code,
        city_id: relocateSite.city_id,
        district_name: relocateSite.district_name,
        original_site_id: relocateSite.site_id,
        new_lat: relocateLat,
        new_lon: relocateLon,
        orig_lat: relocateSite.orig_lat ?? relocateSite.lat,
        orig_lon: relocateSite.orig_lon ?? relocateSite.lon,
        orig_marginal_kwh: relocateSite.marginal_sigma_kwh,
        reason_category: relocateReason,
        reason_note: relocateNote.trim() || "Adjusted location on state map",
        mode: "relocate",
      });
      setRelocateSite(null);
      setRelocateCheck(null);
      await loadWorkspace();
      showToast(`Saved new location for ${relocateSite.site_name}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save site location");
    } finally {
      setSavingRelocate(false);
    }
  };

  const handleResetOriginal = async (siteId: string) => {
    setSavingRelocate(true);
    try {
      await uxApi.resetSiteOverride(siteId);
      setRelocateSite(null);
      setRelocateCheck(null);
      await loadWorkspace();
      showToast("Restored original recommended coordinates");
    } finally {
      setSavingRelocate(false);
    }
  };

  const handleSelectSite = (siteId: string) => {
    if (relocateSite && relocateSite.site_id !== siteId) {
      setRelocateSite(null);
      setRelocateCheck(null);
    }
    setSelectedSiteId(siteId);
    const match = rankedSites.find((s) => s.site_id === siteId);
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
        ask_inr_cr: Math.max(1, askCr),
        narrative_summary: narrative,
        narrative_assumptions: assumptions,
        target_year: 2026,
        scenario: "base",
      });
      await loadWorkspace();
      setCreatingNewProposal(false);
      showToast("Proposal draft saved");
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
      showToast("Official proposal submitted to Central Govt");
    }
  };

  const startFreshProposal = () => {
    const needCr = summary?.cost_to_close.total_inr_cr ?? askCr;
    const remainingCr = Math.max(5, Math.round((needCr - allocatedCr) * 10) / 10);
    setScopeMode("ALL_DISTRICTS");
    setSelectedProposalDists([]);
    setCustomAskEnabled(allocatedCr > 0);
    setAskCr(allocatedCr > 0 && remainingCr > 0 ? remainingCr : needCr);
    setNarrative(
      `Supplementary EV charging deployment proposal for ${summary?.name ?? code} covering remaining district deficits.`,
    );
    setCreatingNewProposal(true);
  };

  const handleConfirmPlan = async () => {
    setConfirmingPlan(true);
    setError(null);
    try {
      const chosenDists = Array.from(
        new Set(
          rankedSites
            .filter((s) => checkedSites.has(s.site_id))
            .map((s) => s.district_name),
        ),
      );
      await uxApi.confirmStatePlan(code!, {
        selected_districts: chosenDists,
        selected_site_ids: Array.from(checkedSites),
        target_year: 2026,
        scenario: "base",
      });
      await loadWorkspace();
      showToast(`Confirmed ${checkedSites.size} sites within Central grant!`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to confirm site plan");
    } finally {
      setConfirmingPlan(false);
    }
  };

  const handleStatusChange = async (siteId: string, nextStatus: SiteStatus) => {
    await uxApi.updateSiteStatus(siteId, nextStatus);
    await loadWorkspace();
    showToast(`Updated status to ${nextStatus}`);
  };

  const handleToggleSite = (sid: string) => {
    setCheckedSites((prev) => {
      const next = new Set(prev);
      if (next.has(sid)) next.delete(sid);
      else next.add(sid);
      return next;
    });
  };

  const handleResetToTopBudgetSites = () => {
    setCheckedSites(new Set(rankedSites.filter((s) => s.is_open).map((s) => s.site_id)));
    showToast("Reset selection to top sites fitting Central grant");
  };

  const askedCrDisplay = planBundle?.asked_inr_cr || proposal?.ask_inr_cr || 0;
  const fundedPct = askedCrDisplay > 0 ? Math.min(100, Math.round((allocatedCr / askedCrDisplay) * 100)) : 0;
  const canEditProposal =
    creatingNewProposal || !proposal || ["DRAFT", "RETURNED"].includes(proposal.status);

  return (
    <div
      className={`min-h-screen bg-[#0E1217] text-[#E6EDF3] flex flex-col transition-[padding] duration-200 ${
        stage === "sites" && selectedRankedSite ? "lg:pr-[374px]" : ""
      }`}
    >
      {/* Top Header */}
      <header className="border-b border-white/10 bg-[#151B22] px-6 py-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <Link to="/" className="rounded-lg p-1.5 border border-white/10 text-[#8B98A5] hover:text-[#2DD4BF]">
            <ArrowLeft className="h-4 w-4" />
          </Link>
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-wider text-[#2DD4BF]">
              State Nodal Workspace · {summary?.iso_code ?? code}
            </div>
            <h1 className="text-base font-bold">{summary?.name ?? code} EV Charging Plan</h1>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs tabular-nums">
          <div className="flex items-center gap-1.5 rounded-xl bg-[#0E1217] border border-white/10 px-3 py-1.5">
            <span className="text-[#8B98A5]">Full Gap Need:</span>
            <strong className="text-[#F5F2EB]">
              {fmtCrore(summary?.cost_to_close.total_inr_cr ?? 0)}
            </strong>
          </div>
          <div className="flex items-center gap-1.5 rounded-xl bg-[#0E1217] border border-white/10 px-3 py-1.5">
            <span className="text-[#8B98A5]">Proposed:</span>
            <strong className="text-[#F5F2EB]">
              {askedCrDisplay > 0 ? fmtCrore(askedCrDisplay) : "Not submitted"}
            </strong>
          </div>
          <div className="flex items-center gap-1.5 rounded-xl bg-[#0E1217] border border-teal-400/35 px-3 py-1.5">
            <span className="text-[#8B98A5]">Central Grant:</span>
            <strong className="text-[#5EEAD4]">
              {allocatedCr > 0 ? fmtCrore(allocatedCr) : "Pending"}
            </strong>
            {allocatedCr > 0 && askedCrDisplay > 0 && (
              <span className="rounded bg-teal-500/20 px-1.5 py-0.5 text-[10px] font-bold text-teal-200">
                {fundedPct}%
              </span>
            )}
          </div>
          <div className={`rounded-xl border px-2.5 py-1.5 text-[11px] font-bold ${statusPillCls(proposal?.status)}`}>
            {proposal ? `${proposal.status}${proposal.reference_no ? ` · ${proposal.reference_no}` : ""}` : "NEW PROPOSAL"}
          </div>
          <Link to="/help" className="text-[#8B98A5] hover:text-[#E6EDF3] ml-1">
            Methodology
          </Link>
        </div>
      </header>

      {/* Simple 2-Stage Navigation Bar */}
      <div className="border-b border-white/10 bg-[#12171E] px-6 py-2.5">
        <div className="max-w-[1600px] mx-auto flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => {
                setStage("proposal");
                setRelocateSite(null);
                setSelectedSiteId(null);
              }}
              className={`flex items-center gap-2 rounded-xl px-4 py-2 text-xs font-bold border transition-all ${
                stage === "proposal"
                  ? "bg-teal-500/20 border-[#2DD4BF] text-[#5EEAD4]"
                  : "bg-[#151B22] border-white/10 text-[#B8B1BE] hover:text-white"
              }`}
            >
              <span className="flex h-5 w-5 items-center justify-center rounded-full bg-white/10 text-[11px]">
                1
              </span>
              <div className="text-left">
                <div>District Need &amp; Submit Proposal</div>
                <div className="text-[10px] font-normal text-[#8B98A5]">
                  Zero-disparity charger ask across districts
                </div>
              </div>
            </button>

            <button
              type="button"
              disabled={!hasAllocation}
              onClick={() => setStage("sites")}
              title={
                hasAllocation
                  ? "Inspect top sites fitting Central grant & adjust locations on map"
                  : "Unlocks once Central Officer allocates funds to your state"
              }
              className={`flex items-center gap-2 rounded-xl px-4 py-2 text-xs font-bold border transition-all ${
                stage === "sites"
                  ? "bg-teal-500/20 border-[#2DD4BF] text-[#5EEAD4]"
                  : hasAllocation
                    ? "bg-[#151B22] border-white/10 text-[#B8B1BE] hover:text-white"
                    : "bg-[#151B22]/40 border-white/5 text-[#6E7781] cursor-not-allowed"
              }`}
            >
              <span className="flex h-5 w-5 items-center justify-center rounded-full bg-white/10 text-[11px]">
                {hasAllocation ? "2" : <Lock className="h-3 w-3" />}
              </span>
              <div className="text-left">
                <div>Sanctioned Sites &amp; Map</div>
                <div className="text-[10px] font-normal text-[#8B98A5]">
                  {hasAllocation
                    ? `${checkedSites.size} sites · ${fmtCrore(allocatedCr)} budget`
                    : "Awaiting Central Govt sanction"}
                </div>
              </div>
            </button>
          </div>

          {hasAllocation && stage === "proposal" && (
            <button
              type="button"
              onClick={() => setStage("sites")}
              className="rounded-xl bg-[#2DD4BF] px-4 py-2 text-xs font-bold text-[#0E1217] hover:bg-teal-300"
            >
              View Sanctioned Sites on Map ({fmtCrore(allocatedCr)}) →
            </button>
          )}
        </div>
      </div>

      {/* Returned Banner */}
      {proposal?.status === "RETURNED" && proposal.review_comment && (
        <div className="bg-rose-500/15 border-b border-rose-400/30 px-6 py-2.5 text-xs text-rose-200 flex items-center gap-2">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>
            <strong>Returned by Central Review:</strong> {proposal.review_comment}
          </span>
        </div>
      )}

      {error && (
        <div className="mx-6 mt-4 rounded-xl bg-rose-500/15 border border-rose-400/40 p-3 text-xs text-rose-200 flex items-center justify-between">
          <span>{error}</span>
          <button type="button" onClick={() => setError(null)} className="text-rose-300 hover:text-white">
            Dismiss
          </button>
        </div>
      )}

      {toast && (
        <div className="ux-fade-up fixed bottom-6 left-1/2 -translate-x-1/2 z-50 rounded-full bg-[#1B1824]/95 border border-teal-400/50 px-4 py-2 text-xs font-semibold text-[#5EEAD4] shadow-2xl">
          {toast}
        </div>
      )}

      <main className="flex-1 p-5 max-w-[1600px] w-full mx-auto space-y-5">
        {/* ================= STAGE 1: PROPOSAL & DISTRICT NEED ================= */}
        {stage === "proposal" && summary && (
          <div className="space-y-5">
            {/* 4 Clean KPIs */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 tabular-nums">
              <div className="rounded-xl bg-[#151B22] border border-white/10 p-3.5">
                <div className="flex justify-between text-[11px] text-[#8B98A5]">
                  <span>{focusedDistrictRow ? `${focusedDistrictRow.name} EVs` : "Active EVs"}</span>
                  <MetricInfoButton
                    spec={{
                      title: "Active EV Fleet",
                      summary: "Registered EVs across 2W, 3W, 4W & HD classes.",
                      formula: "VAHAN & State RTO Stock",
                    }}
                  />
                </div>
                <div className="text-xl font-bold mt-1">
                  {fmtCompact(focusedDistrictRow ? focusedDistrictRow.evs : summary.evs)}
                </div>
              </div>

              <div className="rounded-xl bg-[#151B22] border border-white/10 p-3.5">
                <div className="flex justify-between text-[11px] text-[#8B98A5]">
                  <span>Existing Chargers</span>
                  <MetricInfoButton
                    spec={{
                      title: "Existing Public Chargers",
                      summary: "Operational public stations in registry.",
                      formula: "AC Slow + AC Fast + DC Fast + DC Ultra",
                    }}
                  />
                </div>
                <div className="text-xl font-bold mt-1">
                  {(focusedDistrictRow ? focusedDistrictRow.chargers : summary.existing_chargers).toLocaleString("en-IN")}
                </div>
              </div>

              <div className="rounded-xl bg-[#151B22] border border-white/10 p-3.5">
                <div className="flex justify-between text-[11px] text-[#8B98A5]">
                  <span>Charging Disparity</span>
                  <MetricInfoButton
                    spec={{
                      title: "Disparity Index",
                      summary: "Regional charging stress across capacity, coverage & access.",
                      formula: "0.55 × Capacity + 0.25 × Coverage + 0.20 × Access",
                    }}
                  />
                </div>
                <div className="text-xl font-bold text-amber-300 mt-1">
                  {(focusedDistrictRow ? focusedDistrictRow.gap_pct : summary.gap_pct).toFixed(1)}%
                </div>
              </div>

              <div className="rounded-xl bg-[#151B22] border border-teal-400/35 p-3.5">
                <div className="flex justify-between text-[11px] text-[#8B98A5]">
                  <span>Cost to Solve Disparity (0% Gap)</span>
                  <MetricInfoButton
                    spec={{
                      title: "Zero-Disparity Investment Need",
                      summary: "Exact chargers & CapEx to eliminate 100% of charging deficit.",
                      formula: "(AC × Unit Cost + DC × Unit Cost) × 1.22",
                    }}
                  />
                </div>
                <div className="text-xl font-bold text-[#2DD4BF] mt-1">
                  {fmtCrore(
                    focusedDistrictRow ? focusedDistrictRow.cost_cr : summary.cost_to_close.total_inr_cr,
                  )}
                </div>
                <div className="text-[11px] text-[#B8B1BE] mt-0.5">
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

            {/* Map + Simple Proposal Submission Card */}
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
              <div className="lg:col-span-7 space-y-2">
                <WorkspaceDistrictMap
                  districtsGeo={districtsGeo}
                  chargersGeo={chargersGeo}
                  highwaysGeo={highwaysGeo}
                  focusedDistrict={focusedDistrict}
                  sites={[]}
                  selectedSiteId={null}
                  showSites={false}
                  onSelectDistrict={(dName) => setFocusedDistrict(dName)}
                  heightClass="h-[460px]"
                />
                <p className="text-[11px] text-[#8B98A5] px-1">
                  Click any district on the map or table below to inspect its exact charger gap &amp; cost.
                </p>
              </div>

              {/* Right: Clean Proposal Builder / Status Card */}
              <div className="lg:col-span-5 ux-panel rounded-2xl p-4 space-y-4 text-xs">
                <div className="flex items-center justify-between border-b border-white/10 pb-3">
                  <div>
                    <h2 className="text-sm font-bold text-[#F5F2EB]">
                      Zero-Disparity Funding Proposal
                    </h2>
                    <p className="text-[11px] text-[#8B98A5]">
                      Auto-calculated from district charger deficits
                    </p>
                  </div>
                  {proposal?.id && (
                    <button
                      type="button"
                      onClick={() => setPdfPropId(proposal.id)}
                      className="flex items-center gap-1.5 rounded-lg border border-teal-400/40 bg-teal-500/15 px-3 py-1.5 text-[11px] font-semibold text-teal-200 hover:bg-teal-500/25"
                    >
                      <FileText className="h-3.5 w-3.5" />
                      <span>A4 PDF</span>
                    </button>
                  )}
                </div>

                {/* Current Submitted / Allocated Status Box */}
                {proposal && !canEditProposal && (
                  <div className="rounded-xl bg-[#0E1217] border border-white/10 p-3.5 space-y-2.5">
                    <div className="flex items-center justify-between">
                      <span className="font-bold text-[#F5F2EB]">
                        {proposal.reference_no || `Proposal v${proposal.version}`}
                      </span>
                      <span className={`rounded-full border px-2 py-0.5 text-[10px] font-bold ${statusPillCls(proposal.status)}`}>
                        {proposal.status}
                      </span>
                    </div>
                    <div className="grid grid-cols-2 gap-2 tabular-nums">
                      <div className="rounded-lg bg-[#151B22] p-2.5">
                        <div className="text-[10px] text-[#8B98A5]">Amount Requested</div>
                        <div className="text-base font-extrabold text-[#F5F2EB] mt-0.5">
                          {fmtCrore(proposal.ask_inr_cr)}
                        </div>
                      </div>
                      <div className="rounded-lg bg-[#151B22] p-2.5">
                        <div className="text-[10px] text-[#8B98A5]">Central Sanctioned</div>
                        <div className="text-base font-extrabold text-[#5EEAD4] mt-0.5">
                          {allocatedCr > 0 ? fmtCrore(allocatedCr) : "Under Review"}
                        </div>
                      </div>
                    </div>
                    {proposal.review_comment && (
                      <div className="text-[11px] text-amber-200 bg-amber-500/10 border border-amber-400/25 rounded-lg p-2">
                        Central Note: {proposal.review_comment}
                      </div>
                    )}
                    <div className="flex flex-wrap items-center gap-2 pt-1">
                      {proposal.status === "SUBMITTED" && (
                        <button
                          type="button"
                          onClick={async () => {
                            await uxApi.withdrawProposal(proposal.id);
                            await loadWorkspace();
                            showToast("Proposal withdrawn to Draft for editing");
                          }}
                          className="inline-flex items-center gap-1 rounded-lg border border-amber-400/40 bg-amber-500/10 px-3 py-1.5 text-[11px] font-semibold text-amber-200 hover:bg-amber-500/20"
                        >
                          <RotateCcw className="h-3 w-3" />
                          <span>Withdraw &amp; Edit</span>
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={startFreshProposal}
                        className="inline-flex items-center gap-1 rounded-lg border border-white/15 bg-white/5 px-3 py-1.5 text-[11px] font-semibold text-[#E6EDF3] hover:bg-white/10"
                      >
                        <Plus className="h-3 w-3" />
                        <span>New Proposal</span>
                      </button>
                    </div>
                  </div>
                )}

                {/* Clean Proposal Composer */}
                {canEditProposal && (
                  <div className="space-y-3">
                    {creatingNewProposal && proposals.length > 0 && (
                      <div className="flex items-center justify-between text-[11px] text-[#5EEAD4]">
                        <span>Creating new proposal</span>
                        <button
                          type="button"
                          onClick={() => setCreatingNewProposal(false)}
                          className="text-[#8B98A5] hover:text-white"
                        >
                          Cancel
                        </button>
                      </div>
                    )}

                    {/* Coverage Scope Switch */}
                    <div className="grid grid-cols-2 gap-2">
                      <button
                        type="button"
                        onClick={() => setScopeMode("ALL_DISTRICTS")}
                        className={`rounded-xl border px-3 py-2 text-left transition-all ${
                          scopeMode === "ALL_DISTRICTS"
                            ? "bg-teal-500/15 border-[#2DD4BF] text-[#F5F2EB]"
                            : "bg-[#0E1217] border-white/10 text-[#8B98A5] hover:text-white"
                        }`}
                      >
                        <div className="font-bold">All Districts ({distList.length})</div>
                        <div className="text-[10px] opacity-80">Full zero-disparity state plan</div>
                      </button>
                      <button
                        type="button"
                        onClick={() => setScopeMode("SELECTED_DISTRICTS")}
                        className={`rounded-xl border px-3 py-2 text-left transition-all ${
                          scopeMode === "SELECTED_DISTRICTS"
                            ? "bg-teal-500/15 border-[#2DD4BF] text-[#F5F2EB]"
                            : "bg-[#0E1217] border-white/10 text-[#8B98A5] hover:text-white"
                        }`}
                      >
                        <div className="font-bold">Pick Districts ({selectedProposalDists.length})</div>
                        <div className="text-[10px] opacity-80">Select specific districts below</div>
                      </button>
                    </div>

                    {scopeMode === "SELECTED_DISTRICTS" && selectedProposalDists.length === 0 && (
                      <div className="rounded-lg bg-amber-500/10 border border-amber-400/30 px-3 py-2 text-[11px] text-amber-200">
                        Tick districts in the table below to include them in this proposal.
                      </div>
                    )}

                    {/* Calculated Chargers & Total Money Box */}
                    <div className="rounded-xl bg-[#0E1217] border border-teal-400/30 p-3.5 space-y-2 tabular-nums">
                      <div className="flex items-center justify-between">
                        <span className="text-[#8B98A5]">
                          Districts: <strong className="text-[#F5F2EB]">{scopeNeedStats.count}</strong>
                        </span>
                        <span className="text-[#C4BDCA]">
                          <strong className="text-[#5EEAD4]">
                            {scopeNeedStats.ac.toLocaleString("en-IN")} AC
                          </strong>{" "}
                          +{" "}
                          <strong className="text-[#FDE68A]">
                            {scopeNeedStats.dc.toLocaleString("en-IN")} DC
                          </strong>
                        </span>
                      </div>
                      <div className="flex items-center justify-between pt-2 border-t border-white/10">
                        <span className="font-semibold text-[#D8D3DE]">Proposal Amount (₹ Cr)</span>
                        {customAskEnabled ? (
                          <input
                            type="number"
                            step="0.5"
                            min={1}
                            value={askCr}
                            onChange={(e) => setAskCr(Math.max(1, Number(e.target.value) || 1))}
                            className="w-32 rounded-lg bg-[#151B22] border border-teal-400/50 px-2.5 py-1 text-right text-sm font-extrabold text-[#2DD4BF]"
                          />
                        ) : (
                          <span className="text-lg font-extrabold text-[#2DD4BF]">
                            {fmtCrore(askCr)}
                          </span>
                        )}
                      </div>
                      <label className="flex items-center gap-2 text-[11px] text-[#8B98A5] cursor-pointer pt-0.5">
                        <input
                          type="checkbox"
                          checked={customAskEnabled}
                          onChange={(e) => setCustomAskEnabled(e.target.checked)}
                          className="accent-[#2DD4BF]"
                        />
                        <span>Customize ask amount manually (default = exact 0%-gap cost)</span>
                      </label>
                    </div>

                    <label className="block">
                      <span className="text-[#8B98A5]">Proposal Summary Note</span>
                      <textarea
                        rows={2}
                        value={narrative}
                        onChange={(e) => setNarrative(e.target.value)}
                        className="mt-1 w-full rounded-xl bg-[#0E1217] border border-white/15 px-3 py-2 text-[#E6EDF3]"
                      />
                    </label>

                    <div>
                      <button
                        type="button"
                        onClick={() => setShowAssumptions((v) => !v)}
                        className="flex items-center gap-1 text-[11px] text-[#8B98A5] hover:text-white"
                      >
                        {showAssumptions ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                        <span>Technical &amp; DISCOM Assumptions</span>
                      </button>
                      {showAssumptions && (
                        <input
                          type="text"
                          value={assumptions}
                          onChange={(e) => setAssumptions(e.target.value)}
                          className="mt-1.5 w-full rounded-xl bg-[#0E1217] border border-white/15 px-3 py-2 text-[#E6EDF3]"
                        />
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-2 pt-1">
                      <button
                        type="button"
                        disabled={
                          savingProp ||
                          (scopeMode === "SELECTED_DISTRICTS" && selectedProposalDists.length === 0)
                        }
                        onClick={() => void saveDraft()}
                        className="flex items-center gap-1.5 rounded-xl border border-white/15 bg-white/5 px-3.5 py-2 font-semibold hover:bg-white/10 disabled:opacity-40"
                      >
                        <Save className="h-3.5 w-3.5" />
                        <span>Save Draft</span>
                      </button>
                      <button
                        type="button"
                        disabled={
                          savingProp ||
                          (scopeMode === "SELECTED_DISTRICTS" && selectedProposalDists.length === 0)
                        }
                        onClick={() => void handleSubmitProposal()}
                        className="flex-1 flex items-center justify-center gap-1.5 rounded-xl bg-[#2DD4BF] px-4 py-2 font-bold text-[#0E1217] hover:bg-teal-300 disabled:opacity-40"
                      >
                        <Send className="h-3.5 w-3.5" />
                        <span>Submit Proposal</span>
                      </button>
                    </div>
                  </div>
                )}

                {/* Collapsible Submission History */}
                {proposals.length > 0 && (
                  <div className="border-t border-white/10 pt-2.5">
                    <button
                      type="button"
                      onClick={() => setShowHistory((v) => !v)}
                      className="flex w-full items-center justify-between text-[11px] font-semibold text-[#B8B1BE] hover:text-white"
                    >
                      <span>Submission History ({proposals.length})</span>
                      {showHistory ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                    </button>
                    {showHistory && (
                      <div className="mt-2 space-y-1.5 max-h-44 overflow-y-auto pr-1">
                        {proposals.map((p) => (
                          <div
                            key={p.id}
                            className="flex items-center justify-between rounded-lg bg-[#0E1217] border border-white/10 px-2.5 py-2 text-[11px]"
                          >
                            <div className="min-w-0">
                              <div className="font-semibold text-[#F5F2EB] truncate">
                                {p.reference_no || `Draft v${p.version}`} · {fmtCrore(p.ask_inr_cr)}
                              </div>
                              <div className="text-[10px] text-[#8B98A5]">
                                {p.status} · Sanctioned: {fmtCrore(p.allocated_inr_cr)}
                              </div>
                            </div>
                            <button
                              type="button"
                              onClick={() => setPdfPropId(p.id)}
                              className="rounded border border-white/15 px-2 py-1 text-[10px] text-[#5EEAD4] hover:bg-white/10 shrink-0"
                            >
                              PDF
                            </button>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>

            {/* District-Wise Disparity & Charger Proposal Table */}
            <div className="ux-panel rounded-2xl overflow-hidden">
              <div className="px-4 py-3 border-b border-white/10 flex flex-wrap items-center justify-between gap-2 text-xs">
                <div>
                  <h3 className="font-bold text-[#F5F2EB]">
                    District-Wise Charger Proposal ({distList.length} Districts)
                  </h3>
                  <p className="text-[11px] text-[#8B98A5]">
                    {scopeMode === "SELECTED_DISTRICTS"
                      ? "Tick districts to include in your proposal, or click any row to zoom the map."
                      : "Click any district row to inspect it on the state map."}
                  </p>
                </div>
                {focusedDistrict && (
                  <button
                    type="button"
                    onClick={() => setFocusedDistrict(null)}
                    className="rounded-full border border-teal-400/40 bg-teal-500/15 px-3 py-1 text-[11px] font-semibold text-[#5EEAD4]"
                  >
                    Showing {focusedDistrict} · Reset Map
                  </button>
                )}
              </div>
              <div className="max-h-80 overflow-y-auto">
                <table className="w-full text-left text-xs tabular-nums">
                  <thead className="bg-[#0E1217] text-[#8B98A5] sticky top-0 z-10">
                    <tr>
                      {scopeMode === "SELECTED_DISTRICTS" && <th className="px-3 py-2">Include</th>}
                      <th className="px-3 py-2">District</th>
                      <th className="px-3 py-2">Active EVs</th>
                      <th className="px-3 py-2">Existing</th>
                      <th className="px-3 py-2">AC Needed</th>
                      <th className="px-3 py-2">DC Needed</th>
                      <th className="px-3 py-2">Disparity %</th>
                      <th className="px-3 py-2 text-right">Cost to Solve</th>
                    </tr>
                  </thead>
                  <tbody>
                    {distList.map((d) => {
                      const isFoc = focusedDistrict === d.name;
                      const isInProp = selectedProposalDists.includes(d.name);
                      return (
                        <tr
                          key={d.code}
                          onClick={() => setFocusedDistrict(isFoc ? null : d.name)}
                          className={`border-t border-white/5 cursor-pointer transition-colors ${
                            isFoc ? "bg-teal-500/15" : "hover:bg-white/[0.04]"
                          }`}
                        >
                          {scopeMode === "SELECTED_DISTRICTS" && (
                            <td className="px-3 py-2" onClick={(e) => e.stopPropagation()}>
                              <input
                                type="checkbox"
                                checked={isInProp}
                                onChange={(e) =>
                                  setSelectedProposalDists((prev) =>
                                    e.target.checked
                                      ? [...prev, d.name]
                                      : prev.filter((x) => x !== d.name),
                                  )
                                }
                                className="accent-[#2DD4BF]"
                              />
                            </td>
                          )}
                          <td className="px-3 py-2 font-medium text-[#F5F2EB]">{d.name}</td>
                          <td className="px-3 py-2">{fmtCompact(d.evs)}</td>
                          <td className="px-3 py-2">{d.chargers}</td>
                          <td className="px-3 py-2 text-[#7CE8FF]">{d.needed_ac.toLocaleString("en-IN")}</td>
                          <td className="px-3 py-2 text-[#FDE68A]">{d.needed_dc.toLocaleString("en-IN")}</td>
                          <td className="px-3 py-2 text-amber-300">{d.gap_pct.toFixed(1)}%</td>
                          <td className="px-3 py-2 text-right font-semibold text-[#2DD4BF]">
                            {fmtCrore(d.cost_cr)}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}

        {/* ================= STAGE 2: SANCTIONED SITES & MAP ================= */}
        {stage === "sites" && planBundle && (
          <div className="space-y-4">
            {/* Budget & Action Summary Bar */}
            <div className="ux-panel rounded-2xl p-4 flex flex-wrap items-center justify-between gap-4">
              <div className="flex flex-wrap items-center gap-5 text-xs tabular-nums">
                <div>
                  <div className="text-[10.5px] uppercase tracking-wider text-[#8B98A5]">Central Budget</div>
                  <div className="text-lg font-extrabold text-[#5EEAD4]">{fmtCrore(allocatedCr)}</div>
                </div>
                <div>
                  <div className="text-[10.5px] uppercase tracking-wider text-[#8B98A5]">Selected Cost</div>
                  <div
                    className={`text-lg font-extrabold ${
                      selectionTotals.overBudget ? "text-rose-400" : "text-[#F5F2EB]"
                    }`}
                  >
                    {fmtCrore(selectionTotals.spendCr)}
                  </div>
                </div>
                <div>
                  <div className="text-[10.5px] uppercase tracking-wider text-[#8B98A5]">Remaining</div>
                  <div
                    className={`text-lg font-extrabold ${
                      selectionTotals.overBudget ? "text-rose-400" : "text-emerald-300"
                    }`}
                  >
                    {selectionTotals.remainingCr < 0
                      ? `-${fmtCrore(Math.abs(selectionTotals.remainingCr))}`
                      : fmtCrore(selectionTotals.remainingCr)}
                  </div>
                </div>
                <div>
                  <div className="text-[10.5px] uppercase tracking-wider text-[#8B98A5]">Sites Selected</div>
                  <div className="text-lg font-extrabold text-[#F5F2EB]">{selectionTotals.count}</div>
                </div>
                <div>
                  <div className="text-[10.5px] uppercase tracking-wider text-[#8B98A5]">EV Demand Met</div>
                  <div className="text-lg font-extrabold text-[#5EEAD4]">
                    +{fmtEnergy(selectionTotals.kwhDay)}
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={handleResetToTopBudgetSites}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-white/15 bg-[#0E1217] px-3 py-2 text-xs font-medium text-[#D8D3DE] hover:text-white"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  <span>Auto-Pick Top Sites</span>
                </button>
                <button
                  type="button"
                  disabled={confirmingPlan || selectionTotals.overBudget || selectionTotals.count === 0}
                  onClick={() => void handleConfirmPlan()}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-[#2DD4BF] px-4 py-2 text-xs font-bold text-[#0E1217] hover:bg-teal-300 disabled:opacity-45"
                >
                  <ClipboardList className="h-3.5 w-3.5" />
                  <span>
                    {confirmingPlan
                      ? "Saving..."
                      : planBundle.plan_confirmed
                        ? `Update Plan (${selectionTotals.count} sites)`
                        : `Confirm Site Plan (${selectionTotals.count} sites)`}
                  </span>
                </button>
              </div>
            </div>

            {selectionTotals.overBudget && (
              <div className="rounded-xl bg-rose-500/15 border border-rose-400/40 px-4 py-2.5 text-xs text-rose-200 flex items-center justify-between gap-2">
                <span className="flex items-center gap-2">
                  <AlertTriangle className="h-4 w-4 shrink-0" />
                  <span>
                    Selected sites exceed your Central budget by{" "}
                    <strong>{fmtCrore(Math.abs(selectionTotals.remainingCr))}</strong>. Uncheck a site or click{" "}
                    <strong>Auto-Pick Top Sites</strong>.
                  </span>
                </span>
              </div>
            )}

            {/* Main State Hero Map (same map used for viewing AND manual pin relocation!) */}
            <div ref={mapSectionRef} className="space-y-2">
              <WorkspaceDistrictMap
                districtsGeo={districtsGeo}
                chargersGeo={chargersGeo}
                highwaysGeo={highwaysGeo}
                focusedDistrict={focusedDistrict}
                sites={workspaceSites}
                selectedSiteId={selectedSiteId}
                showSites
                onSelectSite={handleSelectSite}
                onSelectDistrict={(dName) => setFocusedDistrict(dName)}
                replaceMode={
                  relocateSite
                    ? {
                        siteName: relocateSite.site_name,
                        origLat: relocateSite.orig_lat ?? relocateSite.lat,
                        origLon: relocateSite.orig_lon ?? relocateSite.lon,
                        customLat: relocateLat,
                        customLon: relocateLon,
                        onMovePin: handleMovePin,
                      }
                    : undefined
                }
                heightClass="h-[560px]"
              />
              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-[#8B98A5] px-1">
                <span>
                  Click any green/indigo pin on the map to understand why it was chosen, toggle inclusion, or move its location directly on the map.
                </span>
                {planBundle.plan_confirmed && (
                  <span className="inline-flex items-center gap-1 text-emerald-300 font-semibold">
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Plan confirmed — rollout status updates enabled below
                  </span>
                )}
              </div>
            </div>

            {/* District Chips + Search + Ranked Sites Table */}
            <div className="ux-panel rounded-2xl p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => setFocusedDistrict(null)}
                    className={`rounded-full px-3 py-1 text-[11px] font-semibold border transition-colors ${
                      !focusedDistrict
                        ? "bg-teal-500/20 border-[#2DD4BF] text-[#5EEAD4]"
                        : "bg-[#0E1217] border-white/15 text-[#B8B1BE] hover:text-white"
                    }`}
                  >
                    All Districts ({rankedSites.length})
                  </button>
                  {fundedDistrictChips.slice(0, 8).map((dc) => {
                    const active = focusedDistrict === dc.name;
                    return (
                      <button
                        key={dc.name}
                        type="button"
                        onClick={() => setFocusedDistrict(active ? null : dc.name)}
                        className={`rounded-full px-3 py-1 text-[11px] font-medium border transition-colors ${
                          active
                            ? "bg-teal-500/20 border-[#2DD4BF] text-[#5EEAD4]"
                            : "bg-[#0E1217] border-white/10 text-[#D8D3DE] hover:border-white/25"
                        }`}
                      >
                        {dc.name} ({dc.count})
                      </button>
                    );
                  })}
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <div className="relative">
                    <Search className="h-3.5 w-3.5 text-[#8B98A5] absolute left-2.5 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      value={siteQuery}
                      onChange={(e) => setSiteQuery(e.target.value)}
                      placeholder="Filter site or district..."
                      className="rounded-lg bg-[#0E1217] border border-white/15 pl-8 pr-3 py-1.5 text-xs text-[#F5F2EB] placeholder:text-[#7E7886] focus:border-[#2DD4BF] focus:outline-none"
                    />
                  </div>
                  <button
                    type="button"
                    onClick={() => setOnlyIncludedSites((v) => !v)}
                    className={`rounded-lg px-3 py-1.5 text-[11px] font-semibold border transition-colors ${
                      onlyIncludedSites
                        ? "bg-emerald-500/20 border-emerald-400/50 text-emerald-300"
                        : "bg-[#0E1217] border-white/15 text-[#B8B1BE] hover:text-white"
                    }`}
                  >
                    {onlyIncludedSites ? "Selected Only" : "Selected + Reserve"}
                  </button>
                </div>
              </div>

              <div className="rounded-xl border border-white/10 overflow-hidden max-h-[420px] overflow-y-auto">
                <table className="w-full text-left text-xs tabular-nums">
                  <thead className="bg-[#0E1217] text-[#8B98A5] sticky top-0 z-10">
                    <tr>
                      <th className="px-3 py-2.5">Fund</th>
                      <th className="px-3 py-2.5">Rank</th>
                      <th className="px-3 py-2.5">Charging Site</th>
                      <th className="px-3 py-2.5">District</th>
                      <th className="px-3 py-2.5">Chargers</th>
                      <th className="px-3 py-2.5">Demand Met</th>
                      <th className="px-3 py-2.5 text-right">Setup Cost</th>
                      <th className="px-3 py-2.5 text-right">Location / Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredRankedSites.map((s) => {
                      const isSel = selectedSiteId === s.site_id;
                      const isIncluded = checkedSites.has(s.site_id);
                      const tr = trackedById.get(s.site_id);
                      const isReloc = Boolean(s.is_relocated || tr?.override);
                      const acCount = s.charger_mix.AC_7_4 ?? 0;
                      const dcCount = s.charger_mix.DC_60 ?? 0;
                      return (
                        <tr
                          key={s.site_id}
                          onClick={() => handleSelectSite(s.site_id)}
                          className={`border-t border-white/5 cursor-pointer transition-colors ${
                            isSel ? "bg-teal-500/15" : "hover:bg-white/[0.04]"
                          }`}
                        >
                          <td className="px-3 py-2.5" onClick={(e) => e.stopPropagation()}>
                            <input
                              type="checkbox"
                              checked={isIncluded}
                              onChange={() => handleToggleSite(s.site_id)}
                              className="accent-[#2DD4BF]"
                            />
                          </td>
                          <td className="px-3 py-2.5 font-mono text-[#B8B1BE]">
                            #{s.state_priority_rank}
                          </td>
                          <td className="px-3 py-2.5">
                            <div className="font-medium text-[#F5F2EB] flex items-center gap-2">
                              <span
                                className={`shrink-0 ${
                                  isSel
                                    ? "h-2.5 w-2.5 rounded-full bg-[#FACC15] border border-[#16141A] ring-1 ring-[#FACC15]"
                                    : isReloc
                                      ? "h-2.5 w-2.5 rounded-full bg-[#06B6D4] border border-[#FEF08A]"
                                      : isIncluded
                                        ? "h-2.5 w-2.5 rounded-full bg-[#10B981] border border-white"
                                        : "h-2 w-2 rotate-45 bg-[#4338CA] border border-[#E0E7FF]"
                                }`}
                              />
                              <span className="truncate max-w-[230px]">{s.site_name}</span>
                              {isReloc && (
                                <span className="rounded bg-cyan-500/20 px-1.5 py-0.5 text-[9.5px] font-semibold text-cyan-200">
                                  Moved
                                </span>
                              )}
                            </div>
                          </td>
                          <td className="px-3 py-2.5 text-[#B8B1BE]">{s.district_name}</td>
                          <td className="px-3 py-2.5 text-[#D8D3DE]">
                            {acCount} AC · {dcCount} DC
                          </td>
                          <td className="px-3 py-2.5 text-[#5EEAD4]">
                            +{Math.round(s.marginal_sigma_kwh)} kWh/d
                          </td>
                          <td className="px-3 py-2.5 text-right font-semibold">
                            ₹{s.spend_lakh.toFixed(1)} L
                          </td>
                          <td
                            className="px-3 py-2.5 text-right"
                            onClick={(e) => e.stopPropagation()}
                          >
                            <div className="inline-flex items-center justify-end gap-1.5">
                              {tr && (
                                <select
                                  value={tr.status === "Cannot build" ? "Planned" : tr.status}
                                  onChange={(e) =>
                                    void handleStatusChange(tr.site_id, e.target.value as SiteStatus)
                                  }
                                  className="rounded-lg bg-[#0E1217] border border-white/15 px-2 py-1 text-[11px] text-[#E6EDF3]"
                                >
                                  {SITE_STATUS_LIST.map((st) => (
                                    <option key={st} value={st}>
                                      {st}
                                    </option>
                                  ))}
                                </select>
                              )}
                              <button
                                type="button"
                                onClick={() => handleStartRelocate(s)}
                                title="Change this site's location manually on the map"
                                className="inline-flex items-center gap-1 rounded-lg border border-teal-400/35 bg-teal-500/10 px-2 py-1 text-[11px] font-semibold text-[#5EEAD4] hover:bg-teal-500/20"
                              >
                                <Move className="h-3 w-3" />
                                <span>Move</span>
                              </button>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}
      </main>

      {/* Right Explainability + Inline Map Relocate Sidebar */}
      {stage === "sites" && (
        <SiteExplainSidebar
          site={selectedRankedSite}
          tracked={selectedTrackedSite}
          isChecked={selectedRankedSite ? checkedSites.has(selectedRankedSite.site_id) : undefined}
          onToggleChecked={handleToggleSite}
          onStatusChange={handleStatusChange}
          relocating={
            relocateSite && selectedRankedSite?.site_id === relocateSite.site_id
              ? {
                  newLat: relocateLat,
                  newLon: relocateLon,
                  check: relocateCheck,
                  checking: checkingRelocate,
                  saving: savingRelocate,
                  reasonCategory: relocateReason,
                  reasonNote: relocateNote,
                  onChangeReasonCategory: setRelocateReason,
                  onChangeReasonNote: setRelocateNote,
                  onChangeCoords: handleMovePin,
                  onSave: handleSaveRelocate,
                  onResetOriginal: () => handleResetOriginal(relocateSite.site_id),
                  onCancel: () => {
                    setRelocateSite(null);
                    setRelocateCheck(null);
                  },
                }
              : null
          }
          onStartRelocate={handleStartRelocate}
          onResetOriginal={handleResetOriginal}
          onClose={() => {
            setRelocateSite(null);
            setRelocateCheck(null);
            setSelectedSiteId(null);
          }}
        />
      )}

      {pdfPropId !== null && (
        <ProposalPdfModal proposalId={pdfPropId} onClose={() => setPdfPropId(null)} />
      )}
    </div>
  );
};
