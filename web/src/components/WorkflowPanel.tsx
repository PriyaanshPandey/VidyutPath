import { useEffect, useState } from "react";
import {
  type AuthUser,
  type BudgetPoolOut,
  type MHIProposalsResponse,
  type ProposalOut,
  type SiteOut,
  type StateAllocationResponse,
  createAllocationApi,
  createBudgetPoolApi,
  downloadSiteDprApi,
  generateProposalApi,
  getMhiProposalsApi,
  getStateAllocationApi,
  listBudgetPoolsApi,
  listProposalsApi,
  listSitesApi,
  loginApi,
  submitProposalApi,
  updateSiteStatusApi,
} from "../api/workflow";

const NEXT_STEP: Record<SiteOut["status"], { next: "approved" | "under_construction" | "completed"; label: string } | null> = {
  shortlisted: { next: "approved", label: "Approve Site" },
  approved: { next: "under_construction", label: "Start Construction" },
  under_construction: { next: "completed", label: "Mark Completed" },
  completed: null,
};

export default function WorkflowPanel() {
  const [email, setEmail] = useState("nodal.mh@urjax.gov.in");
  const [password, setPassword] = useState("");
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<AuthUser | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // State workflow state
  const [fiscalYear, setFiscalYear] = useState("2026-27");
  const [reqAmountCr, setReqAmountCr] = useState(4.5);
  const [proposals, setProposals] = useState<ProposalOut[]>([]);
  const [stateAlloc, setStateAlloc] = useState<StateAllocationResponse | null>(null);
  const [sites, setSites] = useState<SiteOut[]>([]);

  // MHI workflow state
  const [mhiProposals, setMhiProposals] = useState<MHIProposalsResponse | null>(null);
  const [pools, setPools] = useState<BudgetPoolOut[]>([]);
  const [poolAmountCr, setPoolAmountCr] = useState(50);
  const [selectedPoolId, setSelectedPoolId] = useState("");
  const [allocProposalId, setAllocProposalId] = useState("");
  const [allocStateId, setAllocStateId] = useState("");
  const [allocAmountCr, setAllocAmountCr] = useState(4.5);

  const refreshData = async (tok: string, u: AuthUser) => {
    if (u.role === "state") {
      const [propsList, allocData, siteRows] = await Promise.all([
        listProposalsApi(tok),
        getStateAllocationApi(tok),
        listSitesApi(tok),
      ]);
      setProposals(propsList);
      setStateAlloc(allocData);
      setSites(siteRows);
    } else if (u.role === "mhi" || u.role === "admin") {
      const [mhiData, poolList, siteRows] = await Promise.all([
        getMhiProposalsApi(tok),
        listBudgetPoolsApi(tok),
        listSitesApi(tok),
      ]);
      setMhiProposals(mhiData);
      setPools(poolList);
      setSites(siteRows);
      if (poolList[0] && !selectedPoolId) setSelectedPoolId(poolList[0].pool_id);
    }
  };

  useEffect(() => {
    if (token && user) {
      void refreshData(token, user).catch((e: Error) => setStatusMsg(e.message));
    }
  }, [token, user]);

  const handleLogin = async () => {
    setBusy(true);
    setStatusMsg(null);
    try {
      const resp = await loginApi(email, password);
      setToken(resp.access_token);
      setUser(resp.user);
      setPassword("");
    } catch (e) {
      setStatusMsg(e instanceof Error ? e.message : "Login failed");
    } finally {
      setBusy(false);
    }
  };

  const handleGenerateProposal = async () => {
    if (!token || !user) return;
    setBusy(true);
    try {
      await generateProposalApi(token, {
        fiscal_year: fiscalYear,
        requested_amount: reqAmountCr * 1e7,
        scenario: "base",
        alpha: 1.0,
      });
      await refreshData(token, user);
      setStatusMsg("Generated data-backed draft proposal from DB + evplan.");
    } catch (e) {
      setStatusMsg(e instanceof Error ? e.message : "Error");
    } finally {
      setBusy(false);
    }
  };

  const handleSubmitProposal = async (pid: string) => {
    if (!token || !user) return;
    setBusy(true);
    try {
      await submitProposalApi(token, pid);
      await refreshData(token, user);
      setStatusMsg("Proposal submitted to MHI.");
    } catch (e) {
      setStatusMsg(e instanceof Error ? e.message : "Error");
    } finally {
      setBusy(false);
    }
  };

  const handleCreatePool = async () => {
    if (!token || !user) return;
    setBusy(true);
    try {
      const p = await createBudgetPoolApi(token, fiscalYear, poolAmountCr * 1e7);
      setSelectedPoolId(p.pool_id);
      await refreshData(token, user);
      setStatusMsg("Central MHI budget pool created.");
    } catch (e) {
      setStatusMsg(e instanceof Error ? e.message : "Error");
    } finally {
      setBusy(false);
    }
  };

  const handleCreateAllocation = async () => {
    if (!token || !user || !selectedPoolId || !allocStateId) return;
    setBusy(true);
    try {
      const a = await createAllocationApi(token, {
        pool_id: selectedPoolId,
        proposal_id: allocProposalId || null,
        state_id: allocStateId,
        approved_amount: allocAmountCr * 1e7,
      });
      await refreshData(token, user);
      setStatusMsg(`Allocation created & shortlist_sites job queued (${a.shortlist_job_id ?? "queued"}).`);
    } catch (e) {
      setStatusMsg(e instanceof Error ? e.message : "Error");
    } finally {
      setBusy(false);
    }
  };

  const handleAdvanceSite = async (site: SiteOut) => {
    if (!token || !user) return;
    const step = NEXT_STEP[site.status];
    if (!step) return;
    setBusy(true);
    try {
      await updateSiteStatusApi(token, site.site_id, step.next, site.site_name ?? undefined);
      await refreshData(token, user);
      setStatusMsg(
        step.next === "completed"
          ? "Site marked completed; nodal_officer station registered & recompute queued."
          : `Site updated to ${step.next}.`
      );
    } catch (e) {
      setStatusMsg(e instanceof Error ? e.message : "Error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div className="card" style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
        <strong style={{ marginRight: 8 }}>URJA-X Workflow Auth</strong>
        {!user ? (
          <>
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="Email"
              style={{ width: 220 }}
            />
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Password (.env DEMO_*)"
              style={{ width: 200 }}
            />
            <button className="pill-btn active" style={{ width: "auto", padding: "6px 14px" }} disabled={busy} onClick={() => void handleLogin()}>
              Sign In
            </button>
          </>
        ) : (
          <>
            <span className="badge model">{user.role.toUpperCase()}</span>
            <span>{user.email}</span>
            <button
              className="pill-btn"
              style={{ width: "auto", padding: "4px 10px" }}
              onClick={() => {
                setToken(null);
                setUser(null);
              }}
            >
              Sign Out
            </button>
          </>
        )}
        {statusMsg && <span style={{ fontSize: 12, color: "#38bdf8" }}>{statusMsg}</span>}
      </div>

      {user?.role === "state" && (
        <>
          <div className="card">
            <h3>1. State Proposal Builder</h3>
            <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", marginBottom: 10 }}>
              <input value={fiscalYear} onChange={(e) => setFiscalYear(e.target.value)} style={{ width: 110 }} />
              <label style={{ fontSize: 12 }}>
                Budget (₹ Cr):
                <input
                  type="number"
                  value={reqAmountCr}
                  onChange={(e) => setReqAmountCr(Number(e.target.value))}
                  style={{ width: 90, marginLeft: 6 }}
                />
              </label>
              <button className="pill-btn active" style={{ width: "auto", padding: "6px 14px" }} disabled={busy} onClick={() => void handleGenerateProposal()}>
                Generate Data-Backed Proposal
              </button>
            </div>
            {proposals.map((p) => (
              <div key={p.proposal_id} className="mini-box" style={{ marginBottom: 8, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <div>
                  <strong>{p.fiscal_year}</strong> • ₹{(p.requested_amount / 1e7).toFixed(2)} Cr • <span className="badge">{p.status}</span>
                </div>
                {p.status === "draft" && (
                  <button className="pill-btn active" style={{ width: "auto", padding: "4px 10px" }} onClick={() => void handleSubmitProposal(p.proposal_id)}>
                    Submit to MHI
                  </button>
                )}
              </div>
            ))}
          </div>

          <div className="card">
            <h3>2. State Approved Allocations</h3>
            <div>Total Approved: <strong>₹{((stateAlloc?.total_approved_amount ?? 0) / 1e7).toFixed(2)} Cr</strong></div>
          </div>

          <div className="card">
            <h3>3. Shortlisted Deployment Sites & DPRs</h3>
            {sites.map((s) => {
              const step = NEXT_STEP[s.status];
              return (
                <div key={s.site_id} className="mini-box" style={{ marginBottom: 8, display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10 }}>
                  <div>
                    <strong>{s.site_name ?? s.site_id}</strong> ({s.latitude.toFixed(4)}, {s.longitude.toFixed(4)}) •{" "}
                    <span className="badge">{s.status}</span>
                  </div>
                  <div style={{ display: "flex", gap: 6 }}>
                    {s.dpr_path && token && (
                      <button className="pill-btn" style={{ width: "auto", padding: "4px 10px" }} onClick={() => void downloadSiteDprApi(token, s.site_id)}>
                        DPR PDF
                      </button>
                    )}
                    {step && (
                      <button className="pill-btn active" style={{ width: "auto", padding: "4px 10px" }} disabled={busy} onClick={() => void handleAdvanceSite(s)}>
                        {step.label}
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </>
      )}

      {(user?.role === "mhi" || user?.role === "admin") && (
        <div className="card">
          <h3>MHI National Proposals & Fund Allocation</h3>
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginBottom: 12 }}>
            <input type="number" value={poolAmountCr} onChange={(e) => setPoolAmountCr(Number(e.target.value))} style={{ width: 100 }} />
            <button className="pill-btn active" style={{ width: "auto", padding: "6px 12px" }} onClick={() => void handleCreatePool()}>
              Create Budget Pool (₹ Cr)
            </button>
          </div>
          {mhiProposals?.proposals.map((p) => (
            <div key={p.proposal_id} className="mini-box" style={{ marginBottom: 8, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <div>
                <strong>{p.state_name ?? p.state_id}</strong> • {p.fiscal_year} • ₹{(p.requested_amount / 1e7).toFixed(2)} Cr •{" "}
                <span className="badge">{p.status}</span>
              </div>
              {p.status === "submitted" && pools.length > 0 && (
                <button
                  className="pill-btn"
                  style={{ width: "auto", padding: "4px 10px" }}
                  onClick={() => {
                    setAllocProposalId(p.proposal_id);
                    setAllocStateId(p.state_id);
                    setAllocAmountCr(Number((p.requested_amount / 1e7).toFixed(2)));
                  }}
                >
                  Select for Allocation
                </button>
              )}
            </div>
          ))}
          {allocStateId && (
            <div style={{ display: "flex", gap: 8, marginTop: 10, alignItems: "center" }}>
              <select value={selectedPoolId} onChange={(e) => setSelectedPoolId(e.target.value)} style={{ width: 220 }}>
                {pools.map((bp) => (
                  <option key={bp.pool_id} value={bp.pool_id}>
                    {bp.fiscal_year} — ₹{(bp.total_amount / 1e7).toFixed(1)} Cr
                  </option>
                ))}
              </select>
              <input type="number" value={allocAmountCr} onChange={(e) => setAllocAmountCr(Number(e.target.value))} style={{ width: 90 }} />
              <button className="pill-btn active" style={{ width: "auto", padding: "6px 12px" }} onClick={() => void handleCreateAllocation()}>
                Allocate & Queue Shortlisting
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
