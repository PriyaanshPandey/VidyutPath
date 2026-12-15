import React, { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  FileText,
  Inbox,
  IndianRupee,
  RotateCcw,
  ShieldCheck,
  TrendingUp,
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
  const [preview, setPreview] = useState<AllocationPreview | null>(null);
  const [savedOptions, setSavedOptions] = useState<AllocationPreview[]>([]);
  const [allocLoading, setAllocLoading] = useState(false);
  const [allocError, setAllocError] = useState<string | null>(null);
  const [confirmMsg, setConfirmMsg] = useState<string | null>(null);

  // Monitor state
  const [progress, setProgress] = useState<MonitorProgress | null>(null);
  const lastAllocSigRef = useRef<string>("");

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

  const runPreview = async (b = budgetCr, a = alpha, rc = respectCaps) => {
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
      });
      const norm = normalizePreview(res);
      setPreview(norm);
      onAllocationPreview(norm);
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

  // Live-update preview smoothly whenever Budget / alpha / proposal caps change while Allocate tab is active
  useEffect(() => {
    if (!open || tab !== "allocate") return;
    const sig = `${budgetCr}|${alpha}|${respectCaps}|${year}|${scenario}`;
    if (!lastAllocSigRef.current) {
      lastAllocSigRef.current = sig;
      return;
    }
    if (sig === lastAllocSigRef.current) return;
    const timer = window.setTimeout(() => {
      lastAllocSigRef.current = sig;
      void runPreview(budgetCr, alpha, respectCaps);
    }, 350);
    return () => window.clearTimeout(timer);
  }, [open, tab, budgetCr, alpha, respectCaps, year, scenario]);

  if (!open) return null;

  const handleSaveOption = () => {
    if (!preview) return;
    setSavedOptions((prev) => [preview, ...prev].slice(0, 3));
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
      });
      const norm = normalizePreview(res);
      setPreview(norm);
      onAllocationPreview(norm);
      setConfirmMsg(
        `Confirmed ${fmtCrore(norm.allocated_total_inr_cr)} across ${norm.funded_states} states.`,
      );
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
            {proposals.length === 0 ? (
              <p className="text-xs text-stone py-6 px-4 text-center">No state proposals found yet.</p>
            ) : (
              proposals.map((p) => {
                const selected = p.id === selectedPropId;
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
                          p.status === "SUBMITTED"
                            ? "bg-tint-gold border-champagne/60 text-gold-text"
                            : p.status === "ALLOCATED" || p.status === "PLAN_CONFIRMED"
                              ? "bg-tint-sage border-sage/60 text-sage"
                              : p.status === "RETURNED"
                                ? "bg-tint-coral border-dusty-coral/60 text-dusty-coral"
                                : "bg-charcoal border-ash text-stone"
                        }`}
                      >
                        {p.status}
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

        {/* TAB 2: ALLOCATE */}
        {tab === "allocate" && (
          <div className="divide-y divide-ash/70">
            <div className="px-4 py-3.5 space-y-2.5">
              <div>
                <div className="flex justify-between text-xs mb-1">
                  <span className="text-stone">National Investment Envelope</span>
                  <span className="font-bold text-gold-text tabular-nums">{fmtCrore(budgetCr)}</span>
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
                  className="w-full accent-champagne"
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
                  onClick={() => void runPreview()}
                  className="rounded border border-champagne/60 bg-tint-gold py-2 text-xs font-semibold text-gold-text hover:opacity-90 disabled:opacity-50"
                >
                  {allocLoading ? "Solving..." : "Live Preview Split"}
                </button>
                <button
                  type="button"
                  disabled={allocLoading || !preview}
                  onClick={handleSaveOption}
                  className="rounded border border-ash bg-charcoal py-2 text-xs font-medium text-ivory hover:bg-soft-charcoal disabled:opacity-40"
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
                  <div className="flex flex-wrap gap-1.5 text-[10px]">
                    <span className="inline-flex items-center gap-1 rounded bg-tint-sage border border-sage/50 px-2 py-0.5 text-sage">
                      <ShieldCheck className="h-3 w-3" />
                      Σ≤Budget: {String(preview.invariants?.sum_le_budget ?? true)}
                    </span>
                    <span className="inline-flex items-center gap-1 rounded bg-tint-sage border border-sage/50 px-2 py-0.5 text-sage">
                      Each≤Ask: {String(preview.invariants?.each_le_ask ?? true)}
                    </span>
                  </div>

                  {/* Top State Bars */}
                  <div className="max-h-52 overflow-y-auto space-y-1.5 pr-1">
                    {(preview.state_allocations ?? [])
                      .filter((s) => s.allocated_inr_cr > 0)
                      .slice(0, 15)
                      .map((row) => (
                        <button
                          key={row.state_code}
                          type="button"
                          onClick={() => onHighlightState(row.state_code)}
                          className="w-full text-left text-[11px] tabular-nums hover:bg-charcoal rounded px-1 py-0.5 transition-colors"
                        >
                          <div className="flex justify-between gap-2">
                            <span className="text-ivory truncate">{row.state_name}</span>
                            <span className="text-gold-text font-semibold shrink-0">
                              {fmtCrore(row.allocated_inr_cr)}
                              {row.ask_inr_cr != null && (
                                <span className="text-stone font-normal"> / {fmtCrore(row.ask_inr_cr)}</span>
                              )}
                            </span>
                          </div>
                          <div className="h-1.5 rounded-full bg-charcoal overflow-hidden mt-0.5">
                            <div
                              className="h-full rounded-full bg-champagne"
                              style={{
                                width: `${Math.min(100, (row.allocated_inr_cr / Math.max(1, preview.allocated_total_inr_cr || 1)) * 280)}%`,
                              }}
                            />
                          </div>
                        </button>
                      ))}
                  </div>

                  <button
                    type="button"
                    disabled={allocLoading}
                    onClick={() => void handleConfirmAllocation()}
                    className="w-full rounded bg-champagne py-2 text-xs font-bold text-[#0E1418] hover:bg-ivory hover:text-graphite transition-colors"
                  >
                    Confirm & Release State Allocations
                  </button>
                  {confirmMsg && (
                    <p className="text-xs text-sage font-medium text-center">{confirmMsg}</p>
                  )}
                </div>
              </div>
            )}
          </div>
        )}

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
