export type UserRole = "state" | "mhi" | "admin";

export interface AuthUser {
  user_id: string;
  email: string;
  role: UserRole;
  state_id: string | null;
  full_name?: string | null;
  is_active: boolean;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: "bearer";
  user: AuthUser;
}

export interface ProposalOut {
  proposal_id: string;
  state_id: string;
  state_name?: string | null;
  fiscal_year: string;
  requested_amount: number;
  status: "draft" | "submitted" | "under_review" | "accepted" | "rejected";
  payload: Record<string, unknown>;
  submitted_by?: string | null;
  submitted_at?: string | null;
  updated_at?: string | null;
}

export interface MHIStateProposalSummary {
  state_id: string;
  state_name: string;
  state_code?: string | null;
  proposal_count: number;
  total_requested_amount: number;
  by_status: Record<string, number>;
}

export interface MHIProposalsResponse {
  total_proposals: number;
  total_requested_amount: number;
  by_state: MHIStateProposalSummary[];
  proposals: ProposalOut[];
}

export interface BudgetPoolOut {
  pool_id: string;
  fiscal_year: string;
  total_amount: number;
  entered_by?: string | null;
  entered_at: string;
}

export interface AllocationOut {
  allocation_id: string;
  pool_id: string;
  proposal_id?: string | null;
  state_id: string;
  state_name?: string | null;
  fiscal_year?: string | null;
  approved_amount: number;
  allocated_by?: string | null;
  allocated_at: string;
  shortlist_job_id?: string | null;
}

export interface StateAllocationResponse {
  state_id: string;
  state_name?: string | null;
  total_approved_amount: number;
  allocations: AllocationOut[];
}

export interface SiteOut {
  site_id: string;
  allocation_id: string;
  state_id: string;
  candidate_id?: string | null;
  district_id?: string | null;
  site_name?: string | null;
  latitude: number;
  longitude: number;
  status: "shortlisted" | "approved" | "under_construction" | "completed";
  estimated_cost_inr?: number | null;
  planned_config: Record<string, unknown>;
  reasoning_scores: Record<string, unknown>;
  dpr_path?: string | null;
  completed_at?: string | null;
  station_id?: string | null;
}

async function apiJson<T>(url: string, options: RequestInit = {}): Promise<T> {
  const res = await fetch(url, options);
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

function authHeaders(token: string): Record<string, string> {
  return {
    Authorization: `Bearer ${token}`,
    "Content-Type": "application/json",
  };
}

export const loginApi = (email: string, password: string) =>
  apiJson<TokenResponse>("/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });

export const generateProposalApi = (
  token: string,
  body: { fiscal_year: string; requested_amount: number; scenario: "low" | "base" | "high"; alpha: number }
) =>
  apiJson<ProposalOut>("/proposals/generate", {
    method: "POST",
    headers: authHeaders(token),
    body: JSON.stringify(body),
  });

export const listProposalsApi = (token: string) =>
  apiJson<ProposalOut[]>("/proposals", { headers: authHeaders(token) });

export const submitProposalApi = (token: string, proposalId: string) =>
  apiJson<ProposalOut>(`/proposals/${proposalId}/submit`, {
    method: "POST",
    headers: authHeaders(token),
  });

export const getMhiProposalsApi = (token: string) =>
  apiJson<MHIProposalsResponse>("/mhi/proposals", { headers: authHeaders(token) });

export const listBudgetPoolsApi = (token: string) =>
  apiJson<BudgetPoolOut[]>("/mhi/budget-pools", { headers: authHeaders(token) });

export const createBudgetPoolApi = (token: string, fiscal_year: string, total_amount: number) =>
  apiJson<BudgetPoolOut>("/mhi/budget-pool", {
    method: "POST",
    headers: authHeaders(token),
    body: JSON.stringify({ fiscal_year, total_amount }),
  });

export const createAllocationApi = (
  token: string,
  body: { pool_id: string; proposal_id?: string | null; state_id: string; approved_amount: number }
) =>
  apiJson<AllocationOut>("/mhi/allocations", {
    method: "POST",
    headers: authHeaders(token),
    body: JSON.stringify(body),
  });

export const getStateAllocationApi = (token: string) =>
  apiJson<StateAllocationResponse>("/state/allocation", { headers: authHeaders(token) });

export const listSitesApi = (token: string) =>
  apiJson<SiteOut[]>("/sites", { headers: authHeaders(token) });

export const updateSiteStatusApi = (
  token: string,
  siteId: string,
  status: "approved" | "under_construction" | "completed",
  stationName?: string
) =>
  apiJson<SiteOut>(`/sites/${siteId}/status`, {
    method: "PATCH",
    headers: authHeaders(token),
    body: JSON.stringify({ status, station_name: stationName }),
  });

export async function downloadSiteDprApi(token: string, siteId: string): Promise<void> {
  const res = await fetch(`/sites/${siteId}/dpr`, { headers: { Authorization: `Bearer ${token}` } });
  if (!res.ok) throw new Error(`DPR download failed (${res.status})`);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `dpr_${siteId}.pdf`;
  a.click();
  URL.revokeObjectURL(url);
}
