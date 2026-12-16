import React, { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  FileText,
  Inbox,
  IndianRupee,
  Lock,
  RotateCcw,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  TrendingUp,
  Unlock,
  X,
} from "lucide-react";
import { uxApi } from "../api";
import type {
  AllocationPreview,
  MapLens,
  MonitorProgress,
  Proposal,
  ScenarioId,
} from "../types";
import { fmtCrore, fmtEnergy } from "../utils";
import { ProposalPdfModal } from "./ProposalPdfModal";

export type ConsoleTab = "inbox" | "allocate" | "monitor";

interface CentralConsoleDrawerProps {
  open: boolean;
  tab: ConsoleTab;
  onTabChange: (t: ConsoleTab) => void;
  onClose: () => void;
  year: number;
  scenario: ScenarioId;
  onHighlightState: (stateCode: string) => void;
  onLensChange: (l: MapLens) => void;
  onAllocationPreview: (preview: AllocationPreview | null) => void;
  onProposalsLoaded: (props: Proposal[]) => void;
  onProgressLoaded: (prog: MonitorProgress | null) => void;
}

export const CentralConsoleDrawer: React.FC<CentralConsoleDrawerProps> = ({
  open,
  tab,
  onTabChange,
  onClose,
  year,
  scenario,
  onHighlightState,
  onLensChange,
  onAllocationPreview,
  onProposalsLoaded,
  onProgressLoaded,
}) => {
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [selectedPropId, setSelectedPropId] = useState<number | null>(null);
  const [reviewComment, setReviewComment] = useState("");
  const [pdfPropId, setPdfPropId] = useState<number | null>(null);

  // Allocate state
  const [budgetCr, setBudgetCr] = useState<number>(600);
  const [alpha, setAlpha] = useState<number>(1.0);
  const [respectCaps, setRespectCaps] = useState(true);
  const [customOverrides, setCustomOverrides] = useState<Record<string, number>>({});
  const [editingCustom, setEditingCustom] = useState(false);
  const [preview, setPreview] = useState<AllocationPreview | null>(null);
  const [savedOptions, setSavedOptions] = useState<AllocationPreview[]>([]);
  const [allocLoading, setAllocLoading] = useState(false);
  const [allocError, setAllocError] = useState<string | null>(null);
  const [confirmMsg, setConfirmMsg] = useState<string | null>(null);
  const [toastBanner, setToastBanner] = useState<{
    text: string;
    tone: "teal" | "emerald" | "amber";
  } | null>(null);

  // Monitor state
  const [progress, setProgress] = useState<MonitorProgress | null>(null);
  const lastAllocSigRef = useRef<string>("");
  const toastTimerRef = useRef<number | null>(null);

  const pushToast = (text: string, tone: "teal" | "emerald" | "amber" = "teal") => {
    if (toastTimerRef.current !== null) {
      window.clearTimeout(toastTimerRef.current);
    }
    setToastBanner({ text, tone });
    toastTimerRef.current = window.setTimeout(() => {
      setToastBanner(null);
      toastTimerRef.current = null;
    }, 3200);
  };

  useEffect(() => {
    return () => {
      if (toastTimerRef.current !== null) {
        window.clearTimeout(toastTimerRef.current);
      }
    };
  }, []);

  const cleanOverrides = (ov: Record<string, number>): Record<string, number> | undefined => {
    const out: Record<string, number> = {};
    for (const [k, v] of Object.entries(ov)) {
      if (Number.isFinite(v) && v >= 0) {
        out[k] = Number(v);
      }
    }
    return Object.keys(out).length > 0 ? out : undefined;
  };

  const normalizePreview = (raw: unknown): AllocationPreview => {
    const obj = (raw ?? {}) as Record<string, unknown>;
    const metrics = (obj.metrics ?? {}) as Record<string, unknown>;
    const inv = (obj.invariants ?? {}) as Record<string, unknown>;
    return {
      allocation_id: Number(obj.allocation_id ?? obj.id ?? 0) || undefined,
      total_budget_inr_cr: Number(obj.total_budget_inr_cr ?? 0),
      allocated_total_inr_cr: Number(
        obj.allocated_total_inr_cr ?? metrics.allocated_total_inr_cr ?? 0,
      ),
      alpha: Number(obj.alpha ?? 1.0),
      target_year: Number(obj.target_year ?? year),
      scenario: String(obj.scenario ?? scenario),
      funded_states: Number(obj.funded_states ?? metrics.funded_states ?? 0),
      total_added_kwh_day: Number(obj.total_added_kwh_day ?? metrics.total_added_kwh_day ?? 0),
      gini_service_ratio: Number(obj.gini_service_ratio ?? metrics.gini_service_ratio ?? 0),
      atkinson_service_ratio: Number(
        obj.atkinson_service_ratio ?? metrics.atkinson_service_ratio ?? 0,
      ),
      invariants: {
        sum_le_budget: Boolean(inv.sum_le_budget ?? true),
        each_le_ask: Boolean(inv.each_le_ask ?? true),
        all_nonnegative: Boolean(inv.all_nonnegative ?? true),
      },
      state_allocations: Array.isArray(obj.state_allocations) ? obj.state_allocations : [],
    };
  };

  const loadInbox = async () => {
    const res = await uxApi.listProposals();
    setProposals(res.proposals);
    onProposalsLoaded(res.proposals);
  };

  const loadMonitor = async () => {
    const res = await uxApi.getMonitorProgress();
    setProgress(res);
    onProgressLoaded(res);
  };

  const runPreview = async (
    b = budgetCr,
    a = alpha,
    rc = respectCaps,
    ov = customOverrides,
    announceToast = false,
  ) => {
    setAllocLoading(true);
    setAllocError(null);
    setConfirmMsg(null);
    try {
      const res = await uxApi.previewAllocation({
        budget_inr_cr: b,
        alpha: a,
        target_year: year,
        scenario,
        respect_proposal_caps: rc,
        state_overrides_cr: cleanOverrides(ov),
      });
      const norm = normalizePreview(res);
      setPreview(norm);
      onAllocationPreview(norm);
      if (announceToast) {
        const customCount = Object.keys(cleanOverrides(ov) ?? {}).length;
        pushToast(
          customCount > 0
            ? `Split updated (${customCount} custom locked): ${fmtCrore(norm.allocated_total_inr_cr)}`
            : `Split updated: ${fmtCrore(norm.allocated_total_inr_cr)} across ${norm.funded_states} states`,
          "teal",
        );
      }
    } catch (err) {
      setAllocError(err instanceof Error ? err.message : "Failed to compute allocation split");
    } finally {
      setAllocLoading(false);
    }
  };

  useEffect(() => {
    if (!open) return;
    if (tab === "inbox") {
      onLensChange("proposals");
      void loadInbox();
    } else if (tab === "allocate") {
      onLensChange("allocation");
      if (!preview) {
        void uxApi
          .getLatestAllocation()
          .then((r) => {
            if (r.allocation) {
              const norm = normalizePreview(r.allocation);
              const ovSig = JSON.stringify(
                Object.entries(customOverrides).sort(([a], [b]) => a.localeCompare(b)),
              );
              lastAllocSigRef.current = `${norm.total_budget_inr_cr}|${norm.alpha}|${respectCaps}|${year}|${scenario}|${ovSig}`;
              setBudgetCr(norm.total_budget_inr_cr || 600);
              setAlpha(norm.alpha ?? 1.0);
              setPreview(norm);
              onAllocationPreview(norm);
            } else {
              void runPreview();
            }
          })
          .catch(() => {
            void runPreview();
          });
      }
    } else if (tab === "monitor") {
      onLensChange("progress");
      void loadMonitor();
    }
  }, [open, tab]);

  // Live-update preview smoothly whenever Budget / alpha / proposal caps / custom overrides change while Allocate tab is active
  useEffect(() => {
    if (!open || tab !== "allocate") return;
    const ovSig = JSON.stringify(
      Object.entries(customOverrides).sort(([a], [b]) => a.localeCompare(b)),
    );
    const sig = `${budgetCr}|${alpha}|${respectCaps}|${year}|${scenario}|${ovSig}`;
    if (!lastAllocSigRef.current) {
      lastAllocSigRef.current = sig;
      return;
    }
    if (sig === lastAllocSigRef.current) return;
    const timer = window.setTimeout(() => {
      lastAllocSigRef.current = sig;
      void runPreview(budgetCr, alpha, respectCaps, customOverrides, false);
    }, 280);
    return () => window.clearTimeout(timer);
  }, [open, tab, budgetCr, alpha, respectCaps, customOverrides, year, scenario]);

  if (!open) return null;

  const handleSaveOption = () => {
    if (!preview) return;
    const nextCount = Math.min(3, savedOptions.length + 1);
    setSavedOptions((prev) => [preview, ...prev].slice(0, 3));
    pushToast(`Saved Option #${nextCount} (${fmtCrore(preview.allocated_total_inr_cr)}) for comparison`, "teal");
  };

  const handleConfirmAllocation = async () => {
    setAllocLoading(true);
    setAllocError(null);
    try {
      const res = await uxApi.confirmAllocation({
        budget_inr_cr: budgetCr,
        alpha,
        target_year: year,
        scenario,
        respect_proposal_caps: respectCaps,
        state_overrides_cr: cleanOverrides(customOverrides),
      });
      const norm = normalizePreview(res);
      setPreview(norm);
      onAllocationPreview(norm);
      const msg = `Released ${fmtCrore(norm.allocated_total_inr_cr)} across ${norm.funded_states} states.`;
      setConfirmMsg(msg);
      pushToast(msg, "emerald");
      void loadInbox();
      void loadMonitor();
    } catch (err) {
      setAllocError(err instanceof Error ? err.message : "Failed to confirm allocation");
    } finally {
      setAllocLoading(false);
    }
  };

  const handleReviewAction = async (propId: number, action: "return" | "accept") => {
    if (action === "return") {
      await uxApi.returnProposal(propId, reviewComment || "Returned for district breakdown clarification.");
    } else {
      await uxApi.acceptProposal(propId, reviewComment || "Accepted for national allocation round.");
    }
    setReviewComment("");
    await loadInbox();
  };

  return (
    <>
      <aside className="pointer-events-auto ux-slide-right absolute top-0 right-0 bottom-0 z-20 w-96 max-w-[85vw] h-full bg-rail/50 backdrop-blur-lg rounded-none border-y-0 border-r-0 border-l border-ash flex flex-col divide-y divide-ash/70 overflow-y-auto">
        <div className="px-4 pt-3.5 pb-3 space-y-2.5">
          <div className="flex items-center justify-between">
            <div>
              <span className="text-[10px] font-bold uppercase tracking-wider text-gold-text">
                Central Officer Console
              </span>
              <h2 className="text-sm font-bold text-ivory">MHI / ICAT Sanction & Oversight</h2>
            </div>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close central console"
              className="rounded p-1.5 text-stone hover:text-ivory hover:bg-soft-charcoal"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          {/* Drawer Tabs */}
          <div className="grid grid-cols-3 divide-x divide-ash rounded bg-graphite border border-ash overflow-hidden">
            {(
              [
                { id: "inbox", label: "Inbox", icon: Inbox },
                { id: "allocate", label: "Allocate", icon: IndianRupee },
                { id: "monitor", label: "Monitor", icon: TrendingUp },
              ] as const
            ).map(({ id, label, icon: Icon }) => (
              <button
                key={id}
                type="button"
                onClick={() => onTabChange(id)}
                className={`flex items-center justify-center gap-1.5 py-2 text-xs font-semibold transition-colors ${
                  tab === id
                    ? "bg-champagne text-[#0E1418] font-bold"
                    : "text-stone hover:text-ivory hover:bg-charcoal"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                <span>{label}</span>
              </button>
            ))}
          </div>
        </div>

        {/* TAB 1: INBOX */}
        {tab === "inbox" && (
          <div className="divide-y divide-ash/70">
            {proposals.length > 0 && (
              <div className="flex items-center justify-between bg-graphite px-4 py-2 text-[11px] tabular-nums">
                <span className="text-stone">
                  <strong className="text-ivory">
                    {proposals.filter((p) => p.status === "SUBMITTED").length}
                  </strong>{" "}
                  pending ·{" "}
                  <strong className="text-gold-text">
                    {fmtCrore(proposals.reduce((s, p) => s + p.ask_inr_cr, 0))}
                  </strong>{" "}
                  total ask
                </span>
                <button
                  type="button"
                  onClick={() => onTabChange("allocate")}
                  className="font-bold text-gold-text hover:underline"
                >
                  Allocate →
                </button>
              </div>
            )}
            {proposals.length === 0 ? (
              <p className="text-xs text-stone py-6 px-4 text-center">No state proposals found yet.</p>
            ) : (
              [...proposals]
                .sort((a, b) => {
                  const rank = (st: string) => (st === "SUBMITTED" ? 0 : st === "RETURNED" ? 1 : 2);
                  return rank(a.status) - rank(b.status);
                })
                .map((p) => {
                const selected = p.id === selectedPropId;
                const isAccepted =
                  p.status === "SUBMITTED" && p.review_comment.toLowerCase().includes("accepted");
                return (
                  <div
                    key={p.id}
                    onClick={() => {
                      setSelectedPropId(p.id);
                      onHighlightState(p.state_code);
                    }}
                    className={`cursor-pointer px-4 py-3 transition-colors ${
                      selected
                        ? "border-l-[3px] border-l-champagne bg-tint-gold"
                        : "hover:bg-charcoal/70"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="text-xs font-bold text-ivory">
                          {p.state_name}{" "}
                          <span className="font-mono text-[10px] text-stone">({p.iso_code})</span>
                        </div>
                        <div className="text-[10px] font-mono text-stone">
                          {p.reference_no ?? `Draft v${p.version}`}
                        </div>
                      </div>
                      <span
                        className={`rounded px-1.5 py-0.5 text-[10px] font-bold border ${
                          isAccepted || p.status === "SUBMITTED"
                            ? "bg-tint-gold border-champagne/60 text-gold-text"
                            : p.status === "ALLOCATED" || p.status === "PLAN_CONFIRMED"
                              ? "bg-tint-sage border-sage/60 text-sage"
                              : p.status === "RETURNED"
                                ? "bg-tint-coral border-dusty-coral/60 text-dusty-coral"
                                : "bg-charcoal border-ash text-stone"
                        }`}
                      >
                        {isAccepted ? "ACCEPTED" : p.status}
                      </span>
                    </div>

                    <div className="mt-2 flex items-center justify-between text-xs tabular-nums">
                      <span className="text-stone">Ask: <strong className="text-ivory">{fmtCrore(p.ask_inr_cr)}</strong></span>
                      <span className="text-stone">Model: {fmtCrore(p.model_need_inr_cr)}</span>
                    </div>

                    {p.outlier_vs_model && (
                      <div className="mt-1.5 flex items-center gap-1 text-[10px] text-muted-amber">
                        <AlertTriangle className="h-3 w-3" />
                        <span>Ask exceeds model estimate by &gt;35%</span>
                      </div>
                    )}

                    {selected && (
                      <div className="mt-3 pt-2.5 border-t border-ash/70 space-y-2">
                        <p className="text-[11px] text-ivory-soft">{p.narrative_summary}</p>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            setPdfPropId(p.id);
                          }}
                          className="flex w-full items-center justify-center gap-1.5 rounded-sm border border-ash bg-charcoal py-1.5 text-xs font-medium text-ivory hover:bg-soft-charcoal"
                        >
                          <FileText className="h-3.5 w-3.5 text-gold-text" />
                          <span>Open Proposal Document & PDF</span>
                        </button>
                        {p.status === "SUBMITTED" && (
                          <>
                            <input
                              type="text"
                              value={reviewComment}
                              onChange={(e) => setReviewComment(e.target.value)}
                              onClick={(e) => e.stopPropagation()}
                              placeholder="Review note (required if returning)..."
                              className="w-full rounded-sm bg-graphite border border-ash px-2.5 py-1.5 text-xs text-ivory placeholder:text-stone/70 focus:border-champagne focus:outline-none"
                            />
                            <div className="grid grid-cols-2 gap-2">
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  void handleReviewAction(p.id, "return");
                                }}
                                className="flex items-center justify-center gap-1 rounded-sm border border-dusty-coral/60 bg-tint-coral py-1.5 text-xs font-semibold text-dusty-coral hover:opacity-90"
                              >
                                <RotateCcw className="h-3 w-3" />
                                <span>Return</span>
                              </button>
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  void handleReviewAction(p.id, "accept");
                                }}
                                className="flex items-center justify-center gap-1 rounded-sm bg-tint-sage border border-sage/60 py-1.5 text-xs font-semibold text-sage hover:opacity-90"
                              >
                                <CheckCircle2 className="h-3 w-3" />
                                <span>Accept</span>
                              </button>
                            </div>
                          </>
                        )}
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>
        )}

        {/* Floating Toast Pill */}
        {toastBanner && (
          <div
            className={`pointer-events-none sticky top-2 z-30 mx-3 flex items-center gap-2 rounded border px-3 py-2 text-xs font-medium shadow-lg backdrop-blur-md transition-all duration-300 ${
              toastBanner.tone === "emerald"
                ? "border-sage/60 bg-tint-sage text-sage"
                : toastBanner.tone === "amber"
                  ? "border-muted-amber/60 bg-tint-amber text-muted-amber"
                  : "border-champagne/60 bg-tint-gold text-gold-text"
            }`}
          >
            <Sparkles className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate">{toastBanner.text}</span>
          </div>
        )}

        {/* TAB 2: ALLOCATE */}
        {tab === "allocate" && (() => {
          const overrideKeys = Object.keys(customOverrides);
          const overrideSum = overrideKeys.reduce(
            (acc, k) => acc + Math.max(0, Number(customOverrides[k] ?? 0)),
            0,
          );
          const overBudget = overrideSum > budgetCr + 0.05;
          const presetBudgets = [500, 1000, 2000, 3500];
          const submittedStateCodes = new Set(
            proposals
              .filter((p) => ["SUBMITTED", "ALLOCATED", "PLAN_CONFIRMED"].includes(p.status))
              .map((p) => p.state_code),
          );
          const displayRows = (preview?.state_allocations ?? []).filter(
            (s) =>
              submittedStateCodes.has(s.state_code) &&
              (editingCustom || s.allocated_inr_cr > 0 || customOverrides[s.state_code] != null || s.ask_inr_cr != null),
          );

          return (
          <div className="divide-y divide-ash/70">
            <div className="px-4 py-3.5 space-y-2.5">
              <div>
                <div className="flex justify-between text-xs mb-1.5">
                  <span className="text-stone">National Investment Envelope</span>
                  <span className="font-bold text-gold-text tabular-nums">{fmtCrore(budgetCr)}</span>
                </div>
                <input
                  type="range"
                  min={50}
                  max={5000}
                  step={50}
                  value={Math.min(5000, budgetCr)}
                  onChange={(e) => setBudgetCr(Math.max(25, Number(e.target.value) || 25))}
                  className="w-full accent-champagne mb-2 cursor-pointer"
                />
                <div className="grid grid-cols-4 gap-1.5 mb-2">
                  {presetBudgets.map((preset) => {
                    const active = Math.abs(budgetCr - preset) < 0.5;
                    return (
                      <button
                        key={preset}
                        type="button"
                        onClick={() => {
                          setBudgetCr(preset);
                          pushToast(`Envelope set to ${fmtCrore(preset)}`, "teal");
                        }}
                        className={`rounded-sm py-1 text-[11px] font-semibold tabular-nums transition-all duration-150 active:scale-95 border ${
                          active
                            ? "border-champagne bg-tint-gold text-gold-text"
                            : "border-ash bg-graphite text-stone hover:text-ivory hover:bg-charcoal"
                        }`}
                      >
                        ₹{preset >= 1000 ? `${(preset / 1000).toFixed(preset % 1000 === 0 ? 0 : 1)}k` : preset} Cr
                      </button>
                    );
                  })}
                </div>
                <input
                  type="number"
                  min={25}
                  max={25000}
                  step={25}
                  value={budgetCr}
                  onChange={(e) => setBudgetCr(Math.max(25, Number(e.target.value) || 25))}
                  className="w-full rounded-sm bg-graphite border border-ash px-2.5 py-1.5 text-sm font-semibold text-ivory tabular-nums focus:border-champagne focus:outline-none"
                />
              </div>

              <div>
                <div className="flex justify-between text-xs mb-1">
                  <span className="text-stone">Equity Parameter α</span>
                  <span className="text-ivory tabular-nums">
                    {alpha.toFixed(1)} ({alpha === 0 ? "Utilitarian" : alpha === 1 ? "Nash Fair" : "Equity"})
                  </span>
                </div>
                <input
                  type="range"
                  min={0}
                  max={2}
                  step={0.5}
                  value={alpha}
                  onChange={(e) => setAlpha(Number(e.target.value))}
                  className="w-full accent-champagne cursor-pointer"
                />
              </div>

              <label className="flex items-center gap-2 text-xs text-ivory-soft cursor-pointer">
                <input
                  type="checkbox"
                  checked={respectCaps}
                  onChange={(e) => setRespectCaps(e.target.checked)}
                  className="accent-champagne"
                />
                <span>Cap state allocation at submitted Proposal Ask</span>
              </label>

              <div className="grid grid-cols-2 gap-2 pt-1">
                <button
                  type="button"
                  disabled={allocLoading}
                  onClick={() => void runPreview(budgetCr, alpha, respectCaps, customOverrides, true)}
                  className="rounded border border-champagne/60 bg-tint-gold py-2 text-xs font-semibold text-gold-text hover:opacity-90 active:scale-[0.97] transition-all duration-150 disabled:opacity-50"
                >
                  {allocLoading ? "Solving..." : "Live Preview Split"}
                </button>
                <button
                  type="button"
                  disabled={allocLoading || !preview}
                  onClick={handleSaveOption}
                  className="rounded border border-ash bg-charcoal py-2 text-xs font-medium text-ivory hover:bg-soft-charcoal active:scale-[0.97] transition-all duration-150 disabled:opacity-40"
                >
                  Save Option ({savedOptions.length}/3)
                </button>
              </div>
            </div>

            {savedOptions.length > 0 && (
              <div className="px-4 py-3 space-y-1.5">
                <div className="text-[10px] font-semibold uppercase tracking-wider text-stone">
                  Compare Saved Options
                </div>
                <div className="divide-y divide-ash/60 border border-ash rounded overflow-hidden bg-graphite">
                  {savedOptions.map((opt, idx) => (
                    <button
                      key={idx}
                      type="button"
                      onClick={() => {
                        setPreview(opt);
                        onAllocationPreview(opt);
                        pushToast(`Loaded saved Option #${idx + 1}`, "teal");
                      }}
                      className="flex w-full items-center justify-between px-3 py-2 text-[11px] hover:bg-charcoal tabular-nums transition-colors"
                    >
                      <span className="text-ivory">
                        Opt {idx + 1}: {fmtCrore(opt.allocated_total_inr_cr)} (α={opt.alpha})
                      </span>
                      <span className="text-sage font-semibold">+{fmtEnergy(opt.total_added_kwh_day)}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}

            {overBudget && (
              <div className="px-4 py-3 bg-tint-amber border-l-[3px] border-l-muted-amber text-xs text-muted-amber flex items-start gap-2">
                <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-muted-amber" />
                <span>
                  Custom locked shares ({fmtCrore(overrideSum)}) exceed envelope ({fmtCrore(budgetCr)}). Raise budget or reduce locked shares.
                </span>
              </div>
            )}

            {allocError && (
              <div className="px-4 py-3 bg-tint-coral border-l-[3px] border-l-dusty-coral text-xs text-dusty-coral">
                {allocError}
              </div>
            )}

            {preview && (
              <div className="divide-y divide-ash/70">
                <div className="px-4 py-3 flex items-center justify-between text-xs tabular-nums">
                  <span className="text-stone">Allocated / Envelope</span>
                  <strong className="text-gold-text">
                    {fmtCrore(preview.allocated_total_inr_cr ?? 0)} / {fmtCrore(preview.total_budget_inr_cr ?? 0)}
                  </strong>
                </div>
                <div className="grid grid-cols-2 divide-x divide-ash/70 text-[11px] tabular-nums">
                  <div className="px-4 py-2.5 bg-graphite">
                    <div className="text-stone">Added Served</div>
                    <div className="font-bold text-ivory text-sm mt-0.5">
                      +{fmtEnergy(preview.total_added_kwh_day ?? 0)}
                    </div>
                  </div>
                  <div className="px-4 py-2.5 bg-tint-sage">
                    <div className="text-stone">Gini Service Ratio</div>
                    <div className="font-bold text-sage text-sm mt-0.5">
                      {Number(preview.gini_service_ratio ?? 0).toFixed(3)}
                    </div>
                  </div>
                </div>
                <div className="px-4 py-3 space-y-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex flex-wrap gap-1.5 text-[10px]">
                      <span className="inline-flex items-center gap-1 rounded bg-tint-sage border border-sage/50 px-2 py-0.5 text-sage">
                        <ShieldCheck className="h-3 w-3" />
                        Σ≤Budget: {String(preview.invariants?.sum_le_budget ?? true)}
                      </span>
                      <span className="inline-flex items-center gap-1 rounded bg-tint-sage border border-sage/50 px-2 py-0.5 text-sage">
                        Each≤Ask: {String(preview.invariants?.each_le_ask ?? true)}
                      </span>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      {overrideKeys.length > 0 && (
                        <button
                          type="button"
                          onClick={() => {
                            setCustomOverrides({});
                            pushToast("Cleared all custom state shares", "amber");
                          }}
                          className="inline-flex items-center gap-1 rounded border border-muted-amber/50 bg-tint-amber px-2 py-0.5 text-[10px] font-medium text-muted-amber hover:opacity-90 active:scale-95 transition-all"
                        >
                          <RotateCcw className="h-2.5 w-2.5" />
                          Reset ({overrideKeys.length})
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => setEditingCustom((v) => !v)}
                        className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[10px] font-medium transition-all active:scale-95 ${
                          editingCustom
                            ? "border-champagne bg-tint-gold text-gold-text"
                            : "border-ash bg-charcoal text-stone hover:text-ivory"
                        }`}
                      >
                        <SlidersHorizontal className="h-2.5 w-2.5" />
                        {editingCustom ? "Done Editing" : "Customize Shares"}
                      </button>
                    </div>
                  </div>

                  {/* State Allocation Bars (ONLY Inbox-submitted states, with optional custom share lock) */}
                  <div className="text-[10px] font-semibold uppercase tracking-wider text-stone">
                    Inbox-Submitted States ({displayRows.length})
                  </div>
                  <div className="max-h-60 overflow-y-auto space-y-1.5 pr-1">
                    {displayRows.length === 0 ? (
                      <div className="rounded border border-ash bg-graphite px-3 py-4 text-center text-xs text-stone">
                        No states have submitted funding requests in the Inbox yet.
                      </div>
                    ) : (
                      displayRows.map((row) => {
                      const isLocked = customOverrides[row.state_code] != null || Boolean(row.is_custom);
                      const totalAlloc = Math.max(1, preview.allocated_total_inr_cr || 1);
                      const pct = row.share_pct ?? (row.allocated_inr_cr / totalAlloc) * 100;
                      const inputVal =
                        customOverrides[row.state_code] != null
                          ? customOverrides[row.state_code]
                          : Math.round(row.allocated_inr_cr * 10) / 10;

                      return (
                        <div
                          key={row.state_code}
                          className={`rounded px-1.5 py-1 text-[11px] tabular-nums transition-colors ${
                            isLocked
                              ? "bg-tint-amber border border-muted-amber/40"
                              : "hover:bg-charcoal border border-transparent"
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <button
                              type="button"
                              onClick={() => onHighlightState(row.state_code)}
                              className="flex items-center gap-1.5 text-left min-w-0 flex-1"
                            >
                              <span className="text-ivory truncate">{row.state_name}</span>
                              {isLocked && (
                                <span className="inline-flex items-center gap-0.5 rounded bg-tint-amber border border-muted-amber/50 px-1 py-0.2 text-[9px] font-semibold text-muted-amber shrink-0">
                                  <Lock className="h-2.5 w-2.5" />
                                  Locked
                                </span>
                              )}
                            </button>

                            {editingCustom ? (
                              <div className="flex items-center gap-1 shrink-0">
                                <input
                                  type="number"
                                  min={0}
                                  max={budgetCr}
                                  step={5}
                                  value={inputVal}
                                  onChange={(e) => {
                                    const val = Math.max(0, Number(e.target.value) || 0);
                                    setCustomOverrides((prev) => ({ ...prev, [row.state_code]: val }));
                                  }}
                                  className="w-16 rounded-sm bg-graphite border border-ash px-1.5 py-0.5 text-right text-[11px] font-semibold text-ivory focus:outline-none focus:border-muted-amber"
                                />
                                <span className="text-[10px] text-stone">Cr</span>
                                <button
                                  type="button"
                                  title={isLocked ? "Unlock to model split" : "Lock current share"}
                                  onClick={() => {
                                    setCustomOverrides((prev) => {
                                      const next = { ...prev };
                                      if (next[row.state_code] != null) {
                                        delete next[row.state_code];
                                        pushToast(`Unlocked ${row.state_name} to model split`, "teal");
                                      } else {
                                        next[row.state_code] = Math.round(row.allocated_inr_cr * 10) / 10;
                                        pushToast(`Locked ${row.state_name} at ${fmtCrore(next[row.state_code])}`, "amber");
                                      }
                                      return next;
                                    });
                                  }}
                                  className={`rounded p-1 transition-all active:scale-90 ${
                                    isLocked
                                      ? "bg-tint-amber text-muted-amber hover:opacity-90"
                                      : "bg-charcoal text-stone hover:text-ivory"
                                  }`}
                                >
                                  {isLocked ? <Lock className="h-3 w-3" /> : <Unlock className="h-3 w-3" />}
                                </button>
                              </div>
                            ) : (
                              <span
                                className={`font-semibold shrink-0 ${
                                  isLocked ? "text-muted-amber" : "text-gold-text"
                                }`}
                              >
                                {fmtCrore(row.allocated_inr_cr)}
                                <span className="text-[10px] text-stone font-normal ml-1">
                                  ({pct.toFixed(1)}%)
                                </span>
                              </span>
                            )}
                          </div>
                          <div className="h-1.5 rounded-full bg-charcoal overflow-hidden mt-1">
                            <div
                              className={`h-full rounded-full transition-all duration-500 ease-out ${
                                isLocked ? "bg-muted-amber" : "bg-champagne"
                              }`}
                              style={{
                                width: `${Math.min(100, (row.allocated_inr_cr / totalAlloc) * 260)}%`,
                              }}
                            />
                          </div>
                        </div>
                      );
                    }))}
                  </div>

                  <button
                    type="button"
                    disabled={allocLoading || overBudget}
                    onClick={() => void handleConfirmAllocation()}
                    className="w-full rounded bg-champagne py-2 text-xs font-bold text-[#0E1418] hover:bg-ivory hover:text-graphite active:scale-[0.98] transition-all duration-150 disabled:opacity-50"
                  >
                    {allocLoading ? "Releasing Allocation..." : "Confirm & Release State Allocations"}
                  </button>
                  {confirmMsg && (
                    <p className="text-xs text-sage font-medium text-center">{confirmMsg}</p>
                  )}
                </div>
              </div>
            )}
          </div>
          );
        })()}

        {/* TAB 3: MONITOR */}
        {tab === "monitor" && progress && (
          <div className="divide-y divide-ash/70">
            <div className="grid grid-cols-2 divide-x divide-ash/70 text-xs tabular-nums">
              <div className="px-4 py-3">
                <div className="text-stone text-[10px] uppercase tracking-wider font-semibold">Funds Committed</div>
                <div className="text-base font-bold text-gold-text mt-0.5">{fmtCrore(progress.funds_committed_cr)}</div>
              </div>
              <div className="px-4 py-3">
                <div className="text-stone text-[10px] uppercase tracking-wider font-semibold">Sites Replaced</div>
                <div className="text-base font-bold text-muted-amber mt-0.5">{progress.override_count}</div>
              </div>
            </div>

            <div className="px-4 py-3.5">
              <div className="text-[11px] font-bold uppercase tracking-wider text-stone mb-2">Site Pipeline Status</div>
              <div className="space-y-1.5 text-xs tabular-nums">
                {Object.entries(progress.site_counts).map(([st, cnt]) => (
                  <div key={st} className="flex justify-between text-stone">
                    <span>{st}</span>
                    <span className="font-bold text-ivory">{cnt}</span>
                  </div>
                ))}
              </div>
            </div>

            {progress.recent_overrides.length > 0 && (
              <div className="px-4 py-3.5 border-l-[3px] border-l-muted-amber bg-tint-amber space-y-2">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-muted-amber flex items-center gap-1">
                  <AlertTriangle className="h-3.5 w-3.5" />
                  Flagged Site Overrides
                </div>
                {progress.recent_overrides.map((ov, i) => (
                  <div key={i} className="text-[11px] border-t border-ash/70 pt-1.5">
                    <div className="flex justify-between text-ivory">
                      <span className="font-mono">{ov.original_site_id.slice(0, 20)}</span>
                      <span className="text-muted-amber uppercase">{ov.reason_category}</span>
                    </div>
                    <div className="text-stone">
                      Δ served: {ov.delta_served_kwh >= 0 ? "+" : ""}
                      {ov.delta_served_kwh} kWh/d · {ov.reason_note}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </aside>

      {pdfPropId !== null && (
        <ProposalPdfModal proposalId={pdfPropId} onClose={() => setPdfPropId(null)} />
      )}
    </>
  );
};
