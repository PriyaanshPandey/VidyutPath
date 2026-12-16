export type UserRole = "PUBLIC" | "STATE_OFFICER" | "CENTRAL_OFFICER";
export type ScenarioId = "low" | "base" | "high";
export type MapLens = "disparity" | "proposals" | "allocation" | "progress";
export type SummaryLevel = "national" | "state" | "district";
export type ProposalStatus =
  | "DRAFT"
  | "SUBMITTED"
  | "RETURNED"
  | "ALLOCATED"
  | "PLAN_CONFIRMED"
  | "IN_EXECUTION"
  | "COMPLETED";

export type SiteStatus =
  | "Planned"
  | "Site verified"
  | "Under installation"
  | "Completed"
  | "Cannot build";

export interface StateMetaEntry {
  state_code: string;
  iso_code: string;
  state_name: string;
}

export interface UxMeta {
  years: number[];
  horizon_year: number;
  present_year: number;
  scenarios: { id: ScenarioId; label: string; pathway: string }[];
  tier: string;
  data_as_of: string;
  last_sync: string;
  total_states: number;
  total_chargers: number;
  states: StateMetaEntry[];
  official_boundary_note: string;
}

export interface ChargersByType {
  ac_slow: number;
  ac_fast: number;
  dc_fast: number;
  dc_ultra: number;
  other: number;
}

export interface UxSummary {
  level: SummaryLevel;
  id: string;
  iso_code?: string;
  name: string;
  unit_label: string;
  state_code: string | null;
  state_name?: string;
  year: number;
  scenario: string;
  is_forecast: boolean;
  evs: number;
  evs_now: number;
  evs_delta_pct: number;
  existing_chargers: number;
  chargers_by_type: ChargersByType;
  effective_supply_kwh_day: number;
  demand_kwh_day: number;
  demand_now_kwh_day: number;
  g_eff: number;
  gap_pct: number;
  gap_pct_now: number;
  gap_delta_pts: number;
  gap_decomposition: {
    capacity: number;
    coverage: number;
    accessibility: number;
  };
  top_decile_deficit: boolean;
  cost_to_close: {
    total_inr_cr: number;
    now_inr_cr: number;
    needed_ac_units: number;
    needed_dc_units: number;
  };
  forecast: {
    p10_evs: number;
    p50_evs: number;
    p90_evs: number;
    backtest_wmape_pct: number;
    model: string;
    confidence: string;
  };
  provenance: {
    evs: string;
    chargers: string;
    effective_supply: string;
    demand: string;
    gap: string;
    cost: string;
  };
  data_as_of: string;
  tier: string;
}

export interface AuthUser {
  username: string;
  role: UserRole;
  state_code: string | null;
  iso_code?: string | null;
  state_name: string | null;
  display_name: string;
  designation: string;
}

export interface DemoAccount {
  username: string;
  role: UserRole;
  state_code: string | null;
  iso_code?: string | null;
  label: string;
  hint: string;
}

export interface Proposal {
  id: number;
  state_code: string;
  iso_code: string;
  state_name: string;
  reference_no: string | null;
  financial_year: string;
  status: ProposalStatus;
  scope_mode: "ALL_DISTRICTS" | "SELECTED_DISTRICTS";
  selected_districts: string[];
  ask_inr_cr: number;
  model_need_inr_cr: number;
  narrative_summary: string;
  narrative_assumptions: string;
  review_comment: string;
  target_year: number;
  scenario: string;
  version: number;
  allocated_inr_cr: number;
  created_by: string;
  created_at: string;
  updated_at: string;
  submitted_at: string | null;
  outlier_vs_model: boolean;
}

export interface ProposalDocumentPayload {
  document: {
    header: {
      title: string;
      reference_no: string;
      financial_year: string;
      date: string;
      state_code: string;
      state_name: string;
      status: string;
      version: number;
    };
    executive_summary: string;
    state_profile: {
      evs: number;
      existing_chargers: number;
      chargers_by_type: ChargersByType;
      effective_supply_kwh_day: number;
      demand_kwh_day: number;
      gap_pct: number;
      model_need_inr_cr: number;
      ask_inr_cr: number;
    };
    method_note: {
      formula: string;
      description: string;
      provenance_legend: string[];
    };
    district_table: {
      district_code: string;
      district_name: string;
      evs: number;
      existing_chargers: number;
      gap_pct: number;
      ac_units: number;
      dc_units: number;
      cost_inr_cr: number;
    }[];
    phasing: { phase: string; share_pct: number; amount_inr_cr: number }[];
    assumptions: string;
    signatories: { role: string; authority: string }[];
  };
  doc_hash: string;
}

export interface StateAllocationRow {
  state_code: string;
  state_name: string;
  allocated_inr_cr: number;
  ask_inr_cr: number | null;
  demand_kwh_day: number;
  added_served_kwh_day: number;
  new_sites_est: number;
  share_pct?: number;
  is_custom?: boolean;
}

export interface AllocationPreview {
  allocation_id?: number;
  total_budget_inr_cr: number;
  allocated_total_inr_cr: number;
  alpha: number;
  target_year: number;
  scenario: string;
  funded_states: number;
  total_added_kwh_day: number;
  gini_service_ratio: number;
  atkinson_service_ratio: number;
  invariants: {
    sum_le_budget: boolean;
    each_le_ask: boolean;
    all_nonnegative: boolean;
  };
  state_allocations: StateAllocationRow[];
}

export interface RankedDistrictOption {
  city_id: string;
  district_name: string;
  spend_inr_cr: number;
  open_sites: number;
  new_units: number;
  added_kwh_day: number;
  existing_stations: number;
  needed_ac_units?: number;
  needed_dc_units?: number;
  full_need_cr?: number;
}

export interface RankedSiteOption {
  site_idx: number;
  site_id: string;
  site_name: string;
  city_id: string;
  district_name: string;
  state_code: string;
  is_open: boolean;
  site_role?: "recommended" | "proposed" | "candidate";
  recommendation_stage?: string;
  score?: number;
  confidence?: string;
  needs_manual_check?: boolean;
  policy_gap_closed?: number;
  nearest_existing_m?: number;
  reason_codes?: string[];
  kw_total?: number;
  lat: number;
  lon: number;
  parcel_type: string;
  grid_tier: number;
  grid_dist_m: number;
  spare_kw: number;
  pop_density_km2: number;
  ntl_radiance: number;
  nearest_toll_daily_pcu: number;
  charger_mix: Record<string, number>;
  total_units: number;
  spend_inr: number;
  spend_lakh: number;
  marginal_sigma_kwh: number;
  efficiency_kwh_per_lakh: number;
  priority_rank: number;
  state_priority_rank: number;
  orig_lat?: number;
  orig_lon?: number;
  is_relocated?: boolean;
  relocate_reason?: string;
  relocate_note?: string;
  delta_served_kwh?: number;
}

export interface StatePlanBundle {
  state_code: string;
  proposal: Proposal | null;
  allocated_inr_cr: number;
  asked_inr_cr: number;
  plan_confirmed: boolean;
  selected_districts: string[];
  selected_site_ids: string[];
  options: {
    plan_id: string;
    engine_version?: string;
    state_code: string;
    allocated_inr_cr: number;
    has_allocation?: boolean;
    full_need_ac_units?: number;
    full_need_dc_units?: number;
    full_need_inr_cr?: number;
    proposed_sites_count?: number;
    policy_gaps_total?: number;
    policy_gaps_closed?: number;
    funded_sites_count?: number;
    funded_spend_inr_cr?: number;
    ranked_districts: RankedDistrictOption[];
    ranked_sites: RankedSiteOption[];
  };
}

export interface TrackedSite {
  site_id: string;
  state_code: string;
  city_id: string;
  district_name: string;
  site_name: string;
  lat: number;
  lon: number;
  charger_mix: Record<string, number>;
  cost_inr: number;
  marginal_kwh: number;
  status: SiteStatus;
  notes: string;
  updated_at: string;
  override: {
    reason_category: string;
    reason_note: string;
    new_lat: number;
    new_lon: number;
    within_district: boolean;
    snap_to_road_m: number;
    min_spacing_m: number;
    delta_served_kwh: number;
    delta_coverage_pct: number;
  } | null;
}

export interface OverrideCheckResult {
  original_site_id: string;
  state_code: string;
  city_id: string;
  district_name: string;
  new_lat: number;
  new_lon: number;
  shift_km: number;
  within_district: boolean;
  snap_to_road_m: number;
  min_spacing_m: number;
  estimated_served_kwh: number;
  delta_served_kwh: number;
  delta_coverage_pct: number;
  checks_passed: boolean;
}

export interface StrategyMetrics {
  entity_name: string;
  pipeline: { stage: string; value: number; unit: string; provenance: string }[];
  fan_chart: {
    year: number;
    type: string;
    p10_stock: number;
    p50_stock: number;
    p90_stock: number;
  }[];
  backtest_accuracy: {
    state: string;
    model: string;
    tier: string;
    "backtest_wMAPE_%": number;
    confidence: string;
  }[];
  disparity_worked_example: {
    formula: string;
    g_cap_pct: number;
    g_cov_pct: number;
    g_acc_pct: number;
    g_eff_pct: number;
  };
}

export interface MonitorProgress {
  site_counts: Record<string, number>;
  funds_committed_cr: number;
  funds_completed_cr: number;
  override_count: number;
  recent_overrides: {
    original_site_id: string;
    state_code: string;
    reason_category: string;
    reason_note: string;
    delta_served_kwh: number;
    within_district: boolean;
    created_at: string;
  }[];
  states: {
    state_code: string;
    state_name: string;
    status: string;
    allocated_inr_cr: number;
    planned: number;
    verified: number;
    installing: number;
    completed: number;
    replaced: number;
    completion_pct: number;
  }[];
}
