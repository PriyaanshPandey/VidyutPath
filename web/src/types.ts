export interface HealthInfo {
  status: string;
  version: string;
  snapshot_id: string;
  snapshot_date: string;
  n_states: number;
  n_existing_stations: number;
  n_valid_charger_units: number;
}

export interface StateGapRow {
  state_code: string;
  state_name: string;
  active_evs: number;
  demand_kwh_day: number;
  existing_stations: number;
  existing_supply_kwh_day: number;
  unmet_kwh_day: number;
  g_cap: number;
  demand_LEV: number;
  demand_LMV: number;
  demand_HD: number;
  provenance: string;
}

export interface PlanSummary {
  plan_id: string;
  run_id: string;
  scenario: string;
  tier: string;
  alpha: number;
  target_year?: number;
  forecast_pathway?: string;
  requested_budget_inr: number;
  total_spend_inr: number;
  residual_unspent_inr: number;
  reconciliation_rounds: number;
  n_states: number;
  n_funded_states: number;
  n_cities: number;
  n_open_sites: number;
  n_new_chargers: number;
  total_added_kwh_day: number;
  invariants: Record<string, boolean>;
}

export interface PlanStateRow {
  state_code: string;
  state_name?: string;
  demand_kwh_day: number;
  sigma_0_kwh_day: number;
  allocated_budget_inr: number;
  actual_spend_inr: number;
  added_served_kwh_day: number;
  open_sites: number;
  new_units: number;
  service_ratio_after: number;
}

export interface PlanCityRow {
  city_id: string;
  district_name?: string;
  state_code: string;
  state_name?: string;
  lat?: number;
  lon?: number;
  existing_stations?: number;
  allocated_budget_inr: number;
  spend_inr: number;
  open_sites: number;
  new_units: number;
  O1_sigma: number;
  O1_delta_sigma: number;
  O2_cov_demand: number;
  g_acc_after: number;
}

export interface PlacedSiteRow {
  priority_rank: number;
  site_idx: number;
  site_id: string;
  site_name: string;
  city_id: string;
  is_open: boolean;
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
  marginal_sigma_kwh: number;
  efficiency_kwh_per_lakh: number;
}

export interface SiteExplain {
  site_id: string;
  site_name: string;
  city_id: string;
  parcel_type: string;
  lat: number;
  lon: number;
  is_open: boolean;
  charger_mix: Record<string, number>;
  grid_tier: number;
  bays_max: number;
  grid_dist_m: number;
  spare_kw: number;
  pop_density_km2: number;
  ntl_radiance: number;
  nearest_toll_km: number;
  nearest_toll_daily_pcu: number;
  site_cost_inr: number;
  cost_breakdown_inr: Record<string, number>;
  marginal_sigma_kwh: number;
  marginal_gain_per_lakh_inr: number;
  lp_dual_per_kwh: number;
  binding_constraints: string[];
  factor_scores: Record<string, number>;
  recommendation_reasons?: string[];
  alternatives: Array<{
    site_id: string;
    site_name?: string;
    estimated_sigma_gain: number;
    estimated_open_cost_inr: number;
    gain_per_lakh_inr: number;
  }>;
}

export interface ExistingCharger {
  station_id?: string;
  state_code?: string;
  station_name?: string;
  operator?: string;
  govt_private?: string;
  district_raw?: string;
  city_village?: string;
  charger_summary?: string;
  total_connectors?: number;
  total_power_kw?: number;
  access?: string;
  lat: number;
  lon: number;
  effective_supply_kwh_day?: number;
  supply_LEV?: number;
  supply_LMV?: number;
  supply_HD?: number;
}

export interface TrafficPlaza {
  segment_id?: string;
  plaza_name: string;
  lat: number;
  lon: number;
  aadt: number;
  car_jeep_cnt?: number;
  bus_truck_cnt?: number;
}

export interface ForecastOverview {
  states: string[];
  national_summary: {
    primary_level: string;
    forecast_end: string;
    last_actual_month: string;
    last_actual_stock: number;
    projected_2030_stock: number;
    projected_2035_stock: number;
    winning_benchmark_model: string;
    benchmark_pooled_wmape: number;
    benchmark_allindia_wmape: number;
    pca_verdict: string;
    saturation_cap_note: string;
    reconciliation_max_diff: number;
    total_states_forecasted: number;
  };
  state_metrics: Array<Record<string, unknown>>;
  leaderboard: Array<Record<string, unknown>>;
  best_params: Record<string, unknown>;
}

export interface ForecastStateSeries {
  state: string;
  target_year: number;
  pathway: "conservative" | "base" | "optimistic";
  kpis: {
    last_actual_month: string;
    last_actual_stock: number;
    target_stock: number;
    incremental_stock: number;
    target_annual_flow: number;
    yoy_flow_pct: number;
    stock_cagr_pct: number;
    share_of_india_pct: number;
    rank_by_stock: number | null;
    total_states: number;
    model: string;
    tier: string;
    confidence: string;
    backtest_wmape_pct: number;
    n_points: number;
  };
  history: Array<{ month: string; flow: number; stock: number; ev_2w: number; ev_3w: number; ev_4w: number; ev_bus: number }>;
  forecast: Array<{
    month: string;
    flow: number;
    stock: number;
    flow_conservative: number;
    flow_base: number;
    flow_optimistic: number;
    stock_conservative: number;
    stock_base: number;
    stock_optimistic: number;
    flow_p10: number;
    flow_p90: number;
    flow_p2_5: number;
    flow_p97_5: number;
    stock_p10: number;
    stock_p90: number;
    stock_p2_5: number;
    stock_p97_5: number;
  }>;
  annual_table: Array<{
    year: number;
    annual_registrations: number;
    end_of_year_stock: number;
    yoy_flow_pct: number;
    share_of_india_pct: number;
    type: string;
  }>;
  districts: Array<{
    district: string;
    district_share_pct: number;
    projected_stock: number;
    projected_annual_flow: number;
    recent_3y_actual: number;
  }>;
}

export interface ChargerNeedResponse {
  target_year: number;
  pathway: string;
  totals: {
    present_active_evs: number;
    projected_active_evs: number;
    present_demand_kwh_day: number;
    projected_demand_kwh_day: number;
    existing_supply_kwh_day: number;
    projected_deficit_kwh_day: number;
    needed_ac_units: number;
    needed_dc_fast_units: number;
    needed_total_chargers: number;
    needed_power_mw: number;
  };
  states: Array<{
    state_code: string;
    state_name: string;
    growth_multiplier: number;
    present_active_evs: number;
    projected_active_evs: number;
    present_demand_kwh_day: number;
    projected_demand_kwh_day: number;
    existing_stations: number;
    existing_supply_kwh_day: number;
    projected_deficit_kwh_day: number;
    needed_ac_units: number;
    needed_dc_fast_units: number;
    needed_total_chargers: number;
    needed_power_mw: number;
    forecast_model: string;
    forecast_tier: string;
    confidence: string;
    backtest_wmape_pct: number;
  }>;
}

export interface ScenarioCompareRow {
  plan_id: string;
  scenario: string;
  alpha: number;
  total_spend_inr: number;
  funded_states: number;
  total_added_kwh_day: number;
  gini_service_ratio: number;
  atkinson_service_ratio: number;
  bottom_decile_ratio: number;
}

export interface WeightsData {
  setting: string;
  criteria: string[];
  h4_final: Record<string, number>;
  h4_prior_roc: Record<string, number>;
  h4_obj_critic: Record<string, number>;
  lower_bounds: Record<string, number>;
  upper_bounds: Record<string, number>;
}
