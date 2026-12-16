import type {
  AllocationPreview,
  AuthUser,
  DemoAccount,
  MonitorProgress,
  OverrideCheckResult,
  Proposal,
  ProposalDocumentPayload,
  StatePlanBundle,
  StrategyMetrics,
  TrackedSite,
  UxMeta,
  UxSummary,
} from "./types";

const summaryCache = new Map<string, UxSummary>();

async function apiFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    ...init,
  });
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const body = (await res.json()) as { detail?: string };
      if (body.detail) msg = body.detail;
    } catch {
      // ignore json parse error
    }
    throw new Error(msg);
  }
  return (await res.json()) as T;
}

export const uxApi = {
  getMeta(): Promise<UxMeta> {
    return apiFetch("/ux/meta");
  },

  async getSummary(
    level: "national" | "state" | "district",
    id: string | null,
    year: number,
    scenario: string,
  ): Promise<UxSummary> {
    const key = `${level}|${id ?? "IN"}|${year}|${scenario}`;
    const hit = summaryCache.get(key);
    if (hit) return hit;
    const qs = new URLSearchParams({
      level,
      year: String(year),
      scenario,
    });
    if (id) qs.set("id", id);
    const data = await apiFetch<UxSummary>(`/ux/summary?${qs.toString()}`);
    summaryCache.set(key, data);
    return data;
  },

  prefetchSummary(
    level: "national" | "state" | "district",
    id: string | null,
    year: number,
    scenario: string,
  ): void {
    const key = `${level}|${id ?? "IN"}|${year}|${scenario}`;
    if (!summaryCache.has(key)) {
      void this.getSummary(level, id, year, scenario).catch(() => {});
    }
  },

  getStatesGeo(year: number, scenario: string): Promise<GeoJSON.FeatureCollection> {
    return apiFetch(`/ux/geo/state?year=${year}&scenario=${encodeURIComponent(scenario)}`);
  },

  getDistrictsGeo(
    stateCode: string,
    year: number,
    scenario: string,
  ): Promise<GeoJSON.FeatureCollection> {
    return apiFetch(
      `/ux/geo/district?state_code=${encodeURIComponent(stateCode)}&year=${year}&scenario=${encodeURIComponent(scenario)}`,
    );
  },

  getChargersGeo(stateCode?: string | null): Promise<GeoJSON.FeatureCollection> {
    const qs = stateCode ? `?state_code=${encodeURIComponent(stateCode)}&limit=35000` : "?limit=35000";
    return apiFetch(`/ux/layers/chargers${qs}`);
  },

  getPolicyGapsGeo(stateCode: string): Promise<GeoJSON.FeatureCollection> {
    return apiFetch(`/ux/layers/policy-gaps?state_code=${encodeURIComponent(stateCode)}`);
  },

  getHighwaysGeo(): Promise<GeoJSON.FeatureCollection> {
    return apiFetch("/v1/map/highways");
  },

  getTollPlazas(): Promise<{ plazas?: Record<string, unknown>[] } | Record<string, unknown>[]> {
    return apiFetch("/v1/map/traffic");
  },

  getStrategyMetrics(
    level: "national" | "state" | "district",
    id: string | null,
    scenario: string,
  ): Promise<StrategyMetrics> {
    const qs = new URLSearchParams({ level, scenario });
    if (id) qs.set("id", id);
    return apiFetch(`/ux/strategy-metrics?${qs.toString()}`);
  },

  triggerSyncStub(): Promise<{ status: string; enabled: boolean; message: string; last_sync: string }> {
    return apiFetch("/ux/sync", { method: "POST" });
  },

  // Auth
  getAuthMe(): Promise<{ authenticated: boolean; user: AuthUser | null; demo_mode: boolean }> {
    return apiFetch("/ux/auth/me");
  },

  getDemoAccounts(): Promise<{ demo_mode: boolean; accounts: DemoAccount[] }> {
    return apiFetch("/ux/auth/demo-accounts");
  },

  login(username: string, password: string): Promise<{ authenticated: boolean; user: AuthUser }> {
    return apiFetch("/ux/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    });
  },

  logout(): Promise<{ ok: boolean }> {
    return apiFetch("/ux/auth/logout", { method: "POST" });
  },

  // Proposals
  listProposals(): Promise<{ proposals: Proposal[] }> {
    return apiFetch("/ux/proposals");
  },

  saveProposal(payload: {
    state_code: string;
    scope_mode: "ALL_DISTRICTS" | "SELECTED_DISTRICTS";
    selected_districts: string[];
    ask_inr_cr: number;
    narrative_summary: string;
    narrative_assumptions: string;
    target_year: number;
    scenario: string;
  }): Promise<{ proposal: Proposal }> {
    return apiFetch("/ux/proposals", { method: "POST", body: JSON.stringify(payload) });
  },

  submitProposal(proposalId: number): Promise<{ proposal: Proposal; doc_hash: string }> {
    return apiFetch(`/ux/proposals/${proposalId}/submit`, { method: "POST" });
  },

  withdrawProposal(proposalId: number): Promise<{ proposal: Proposal }> {
    return apiFetch(`/ux/proposals/${proposalId}/withdraw`, { method: "POST" });
  },

  returnProposal(proposalId: number, comment: string): Promise<{ proposal: Proposal }> {
    return apiFetch(`/ux/proposals/${proposalId}/return`, {
      method: "POST",
      body: JSON.stringify({ comment }),
    });
  },

  acceptProposal(proposalId: number, comment: string): Promise<{ proposal: Proposal }> {
    return apiFetch(`/ux/proposals/${proposalId}/accept`, {
      method: "POST",
      body: JSON.stringify({ comment }),
    });
  },

  getProposalDocument(proposalId: number): Promise<ProposalDocumentPayload> {
    return apiFetch(`/ux/proposals/${proposalId}/document`);
  },

  // Allocations (Central)
  previewAllocation(payload: {
    budget_inr_cr: number;
    alpha: number;
    target_year: number;
    scenario: string;
    respect_proposal_caps: boolean;
    state_overrides_cr?: Record<string, number>;
    name?: string;
  }): Promise<AllocationPreview> {
    return apiFetch("/ux/allocations/preview", { method: "POST", body: JSON.stringify(payload) });
  },

  confirmAllocation(payload: {
    budget_inr_cr: number;
    alpha: number;
    target_year: number;
    scenario: string;
    respect_proposal_caps: boolean;
    state_overrides_cr?: Record<string, number>;
    name?: string;
  }): Promise<AllocationPreview> {
    return apiFetch("/ux/allocations", { method: "POST", body: JSON.stringify(payload) });
  },

  getLatestAllocation(): Promise<{ exists: boolean; allocation: AllocationPreview | null }> {
    return apiFetch("/ux/allocations/latest");
  },

  // State Workspace Plan & Sites
  getStatePlan(stateCode: string, year: number, scenario: string): Promise<StatePlanBundle> {
    return apiFetch(`/ux/state-plans/${encodeURIComponent(stateCode)}?year=${year}&scenario=${scenario}`);
  },

  confirmStatePlan(
    stateCode: string,
    payload: {
      selected_districts: string[];
      selected_site_ids: string[];
      target_year: number;
      scenario: string;
    },
  ): Promise<{ ok: boolean; confirmed_sites: number }> {
    return apiFetch(`/ux/state-plans/${encodeURIComponent(stateCode)}/confirm`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  listStateSites(stateCode: string): Promise<{ sites: TrackedSite[] }> {
    return apiFetch(`/ux/sites/${encodeURIComponent(stateCode)}`);
  },

  updateSiteStatus(siteId: string, status: string, notes = ""): Promise<{ ok: boolean; status: string }> {
    return apiFetch(`/ux/sites/${encodeURIComponent(siteId)}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status, notes }),
    });
  },

  checkSiteOverride(payload: {
    state_code: string;
    city_id: string;
    district_name: string;
    original_site_id: string;
    new_lat: number;
    new_lon: number;
    orig_lat: number;
    orig_lon: number;
    orig_marginal_kwh: number;
  }): Promise<OverrideCheckResult> {
    return apiFetch("/ux/overrides/check", { method: "POST", body: JSON.stringify(payload) });
  },

  submitSiteOverride(
    siteId: string,
    payload: {
      state_code: string;
      city_id: string;
      district_name: string;
      original_site_id: string;
      new_lat: number;
      new_lon: number;
      orig_lat: number;
      orig_lon: number;
      orig_marginal_kwh: number;
      reason_category: string;
      reason_note: string;
      mode?: "relocate" | "cannot_build";
    },
  ): Promise<{ ok: boolean; check: OverrideCheckResult; flagged_central: boolean }> {
    return apiFetch(`/ux/sites/${encodeURIComponent(siteId)}/override`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  resetSiteOverride(siteId: string): Promise<{ ok: boolean; removed: number }> {
    return apiFetch(`/ux/sites/${encodeURIComponent(siteId)}/override`, {
      method: "DELETE",
    });
  },

  getMonitorProgress(): Promise<MonitorProgress> {
    return apiFetch("/ux/monitor/progress");
  },

  getAuditLog(entity?: string): Promise<{ entries: Record<string, unknown>[] }> {
    const qs = entity ? `?entity=${encodeURIComponent(entity)}` : "";
    return apiFetch(`/ux/audit${qs}`);
  },

  // RecSys v2 Map Layers, Compliance & Recommendation Engine
  getStateGaps(
    stateKey: string,
    horizon = 2030,
    limit = 1200,
  ): Promise<{
    state_id: string;
    state: string;
    horizon_year: number;
    counts: { demand_hexes: number; gap_hexes: number; policy_gaps: number };
    demand_hexes: GeoJSON.FeatureCollection;
    gap_hexes: GeoJSON.FeatureCollection;
    policy_gaps: GeoJSON.FeatureCollection;
  }> {
    return apiFetch(
      `/gaps/${encodeURIComponent(stateKey)}?horizon=${horizon}&limit=${limit}`,
    );
  },

  getStateCompliance(stateKey: string): Promise<{
    state_id: string;
    state: string;
    urban_grid_pct_covered: number;
    highway_km_non_compliant: number;
    latest_recommendation_run?: { run_id: string } | null;
  }> {
    return apiFetch(`/compliance/${encodeURIComponent(stateKey)}`);
  },

  runRecommendV2(payload: {
    state: string;
    budget: number;
    horizon?: number;
    scenario?: "low" | "conservative" | "base" | "high" | "optimistic";
  }): Promise<{ run_id: string; total_sites: number; total_spend_inr: number }> {
    return apiFetch("/recommend/run", { method: "POST", body: JSON.stringify(payload) });
  },

  getRecommendGeoJson(runId: string): Promise<GeoJSON.FeatureCollection> {
    return apiFetch(`/recommend/${encodeURIComponent(runId)}/export?fmt=geojson`);
  },
};
