"""Pydantic contracts and YAML config validators for v2 Charger Site Recommendation Engine."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

REPO_ROOT = Path(__file__).resolve().parents[2]
INDIA_LAT_BOUNDS: tuple[float, float] = (6.0, 37.5)
INDIA_LON_BOUNDS: tuple[float, float] = (68.0, 97.6)


class MopGuidelineRef(BaseModel):
    ref: str
    date: str


class PmEdriveRef(BaseModel):
    gazette: str
    scheme_notification_date: str
    evpcs_operational_guidelines_date: str


class PolicyReferencesConfig(BaseModel):
    mop_evci_guidelines: MopGuidelineRef
    pm_edrive_evpcs: PmEdriveRef


class SpacingRulesConfig(BaseModel):
    urban_grid_km: float = Field(gt=0)
    urban_grid_km_2030: float = Field(gt=0)
    highway_spacing_km: float = Field(gt=0)
    highway_spacing_km_target: float = Field(gt=0)
    heavy_duty_spacing_km: float = Field(gt=0)
    min_gap_to_existing_m: float = Field(ge=0)
    hex_resolution: int = Field(ge=5, le=12)


class PmEdriveMinPowerKw(BaseModel):
    e2w_e3w: float = Field(gt=0)
    e4w: float = Field(gt=0)
    heavy_duty: float = Field(gt=0)


class PmEdriveChargerSpecs(BaseModel):
    total_charger_target: int = Field(gt=0)
    min_power_kw: PmEdriveMinPowerKw


class DecaySpec(BaseModel):
    family: Literal["linear", "exponential", "gaussian"]
    tau0_km: float = Field(ge=0)
    tau1_km: float = Field(gt=0)

    @model_validator(mode="after")
    def _tau1_gt_tau0(self) -> DecaySpec:
        if self.tau1_km <= self.tau0_km:
            raise ValueError("tau1_km must be strictly greater than tau0_km")
        return self


class UpstreamUpgradeCostBenchmarks(BaseModel):
    up_to_50_kw: float = Field(ge=0)
    up_to_100_kw: float = Field(ge=0)
    up_to_150_kw: float = Field(ge=0)
    above_150_kw: float = Field(ge=0)


class LineExtensionCostBenchmarks(BaseModel):
    overhead_min: float = Field(ge=0)
    overhead_max: float = Field(ge=0)
    underground_xlpe_min: float = Field(ge=0)
    underground_xlpe_max: float = Field(ge=0)
    default_overhead_inr_per_km: float = Field(ge=0)
    default_underground_inr_per_km: float = Field(ge=0)


class CostBenchmarksConfig(BaseModel):
    bee_evse_cost_inr: dict[str, float]
    turnkey_hw_inr_per_kw_range: tuple[float, float]
    upstream_station_upgrade_inr: UpstreamUpgradeCostBenchmarks
    line_extension_11kv_inr_per_km: LineExtensionCostBenchmarks


class CandidateV2Config(BaseModel):
    cluster_dedupe_radius_m: float = Field(gt=0)
    poi_type_priority: dict[str, int]
    corridor_step_km: float = Field(gt=0)
    corridor_snap_poi_m: float = Field(gt=0)
    corridor_adjacency_m: float = Field(gt=0)
    near_road_max_m: float = Field(gt=0)
    grid_reachable_max_m: float = Field(gt=0)
    urban_fill_min_pop_km2: float = Field(ge=0)
    corridor_highway_classes: list[str]
    restricted_land_keywords: list[str]


class OtherVehicleEnergyConfig(BaseModel):
    daily_km: float = Field(gt=0)
    kwh_per_km: float = Field(gt=0)
    charge_eff: float = Field(gt=0, le=1.0)
    public_share: float = Field(ge=0, le=1.0)


class DemandSurfaceConfig(BaseModel):
    horizon_years: list[int]
    segment_length_km: float = Field(gt=0)
    toll_interpolation_max_km: float = Field(gt=0)
    fallback_corridor_daily_pcu_by_class: dict[str, float]
    public_charging_need_factor: float = Field(ge=0, le=1.0)
    avg_kwh_per_corridor_charge: float = Field(gt=0)
    total_vehicle_annual_growth: float = Field(ge=0)
    max_ev_traffic_share_cap: float = Field(gt=0, le=1.0)
    include_other_in_bus_truck: bool
    other_vehicle_energy: OtherVehicleEnergyConfig


class DemandDisaggregationWeights(BaseModel):
    """Dasymetric hex allocation weights (`a*pop + b*ntl + c*road + d*poi`); must sum to 1.0."""

    pop_density: float = Field(ge=0.0, le=1.0)
    nightlights: float = Field(ge=0.0, le=1.0)
    road_length_density: float = Field(ge=0.0, le=1.0)
    commercial_poi_density: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _must_sum_to_one(self) -> DemandDisaggregationWeights:
        total = (
            self.pop_density
            + self.nightlights
            + self.road_length_density
            + self.commercial_poi_density
        )
        if not math.isclose(total, 1.0, abs_tol=1e-6):
            raise ValueError(f"demand_disaggregation_weights must sum to 1.0, got {total:.6f}")
        return self


class SupplyConventionsConfig(BaseModel):
    dual_gun_cap_to_cabinet: bool
    kwh_per_kw_day_factor: float = Field(gt=0)
    station_uptime_default: float = Field(gt=0, le=1.0)
    fast_4w_min_kw: float = Field(gt=0)
    highway_min_kw: float = Field(gt=0)
    hdv_station_min_kw: float = Field(gt=0)
    hdv_gun_min_kw: float = Field(gt=0)


class E2SFCACatchmentSpec(BaseModel):
    radius_km: float = Field(gt=0)
    tau0_km: float = Field(ge=0)
    family: Literal["linear", "exponential", "gaussian"]

    @model_validator(mode="after")
    def _radius_gt_tau0(self) -> E2SFCACatchmentSpec:
        if self.radius_km <= self.tau0_km:
            raise ValueError("E2SFCA catchment radius_km must exceed tau0_km")
        return self


class E2SFCAConfig(BaseModel):
    circuity_factor: float = Field(ge=1.0)
    catchments: dict[str, E2SFCACatchmentSpec]
    urban_cluster_min_pop_km2: float = Field(ge=0)
    compliance_corridor_classes: list[str]
    gap_score_demand_ref_kwh_day: float = Field(gt=0)


class RegionClassificationConfig(BaseModel):
    metro_min_pop_km2: float = Field(gt=0)
    urban_min_pop_km2: float = Field(gt=0)
    highway_road_classes: list[str]


class ScoringCatchmentConfig(BaseModel):
    urban_demand_km: float = Field(gt=0)
    highway_demand_km: float = Field(gt=0)
    policy_gap_snap_m: float = Field(gt=0)


class RobustScalingConfig(BaseModel):
    lower_quantile: float = Field(ge=0.0, lt=0.5)
    upper_quantile: float = Field(gt=0.5, le=1.0)


class OperatorPriorConfig(BaseModel):
    enabled: bool
    spatial_block_h3_res: int = Field(ge=2, le=6)
    max_weight: float = Field(ge=0.0, le=0.15)
    n_background_per_positive: int = Field(ge=1)
    random_seed: int


class ScoringV2Config(BaseModel):
    default_horizon_year: int = Field(ge=2026)
    region_classification: RegionClassificationConfig
    catchment_radius_km: ScoringCatchmentConfig
    robust_scaling: RobustScalingConfig
    dwell_suitability_by_poi: dict[str, float]
    road_class_scores: dict[str, float]
    default_station_kw_for_grid_cost: float = Field(gt=0)
    operator_prior: OperatorPriorConfig


class OptimizerStageBConfig(BaseModel):
    charger_mix_types: list[str]
    max_candidates_per_district: int = Field(ge=5, le=500)
    max_cells_per_district: int = Field(ge=10, le=1000)
    high_kw_threshold_hdv: float = Field(gt=0.0)
    bus_share_hdv_trigger: float = Field(ge=0.0, le=1.0)


class OptimizerMilpPilotConfig(BaseModel):
    max_candidates: int = Field(ge=3, le=100)
    max_cells: int = Field(ge=5, le=200)
    time_limit_s: float = Field(gt=0.5, le=300.0)


class OptimizerConfidenceConfig(BaseModel):
    tier_a_min_score: float = Field(ge=0.0, le=1.0)
    tier_b_min_score: float = Field(ge=0.0, le=1.0)


class ProposalV2Config(BaseModel):
    unconstrained_budget_inr: float = Field(gt=0.0)
    residual_disparity_target: float = Field(default=0.02, ge=0.0, le=0.25)
    max_sites_per_district: int = Field(default=50, ge=5, le=200)
    ac_share_of_deficit: float = Field(default=0.42, gt=0.0, lt=1.0)
    dc_share_of_deficit: float = Field(default=0.58, gt=0.0, lt=1.0)
    grid_dist_fallback_m: float = Field(default=5000.0, gt=0.0)


class OptimizerV2Config(BaseModel):
    stage_a_budget_share_cap: float = Field(gt=0.0, le=1.0)
    corridor_candidate_match_radius_m: float = Field(gt=0.0)
    min_district_separation_m: float = Field(ge=0.0)
    max_adaptive_separation_m: float = Field(default=6000.0, ge=0.0)
    adaptive_separation_fill_ratio: float = Field(default=0.55, gt=0.0, le=2.0)
    min_corridor_separation_m: float = Field(default=8000.0, ge=0.0)
    max_sites_per_h3_r8: int = Field(default=1, ge=1, le=5)
    max_sites_per_h3_r7: int = Field(default=1, ge=1, le=10)
    district_max_budget_share: float = Field(default=0.22, gt=0.05, le=1.0)
    district_min_budget_share: float = Field(default=0.025, ge=0.0, le=0.25)
    feeder_tap_cap_km: float = Field(default=3.0, gt=0.0, le=50.0)
    urban_compliance_mix: dict[str, int]
    highway_compliance_mix: dict[str, int]
    hdv_compliance_mix: dict[str, int]
    stage_b: OptimizerStageBConfig
    proposal_v2: ProposalV2Config
    milp_pilot: OptimizerMilpPilotConfig
    confidence: OptimizerConfidenceConfig


class BacktestConfig(BaseModel):
    default_horizon_year: int = Field(ge=2026)
    h3_block_resolution: int = Field(ge=2, le=6)
    held_out_fraction: float = Field(gt=0.0, lt=1.0)
    hit_radii_m: list[float]
    random_baseline_trials: int = Field(ge=5, le=200)
    policy_benchmark_budget_inr: float = Field(gt=0.0)
    monte_carlo_draws: int = Field(ge=10, le=2000)
    weight_perturbation_frac: float = Field(gt=0.0, lt=1.0)
    top_k_stability: int = Field(ge=5, le=100)
    random_seed: int


class PolicyRecsysConfig(BaseModel):
    """Validated v2 policy, spacing, cost benchmark, candidate_v2, demand_surface, E2SFCA, scoring & optimizer schema."""

    policy_references: PolicyReferencesConfig
    spacing_rules: SpacingRulesConfig
    pm_edrive_charger_specs: PmEdriveChargerSpecs
    decay_by_charger_type: dict[str, DecaySpec]
    cost_benchmarks: CostBenchmarksConfig
    candidate_v2: CandidateV2Config
    demand_surface: DemandSurfaceConfig
    supply_conventions: SupplyConventionsConfig
    e2sfca: E2SFCAConfig
    scoring_v2: ScoringV2Config
    optimizer_v2: OptimizerV2Config
    backtest: BacktestConfig


class RecsysWeights(BaseModel):
    """Component weights for v2 site scoring (`config/weights.yaml`); must sum to 1.0."""

    demand_gap: float = Field(ge=0.0, le=1.0)
    policy_spacing_gap: float = Field(ge=0.0, le=1.0)
    traffic_corridor: float = Field(ge=0.0, le=1.0)
    grid_readiness: float = Field(ge=0.0, le=1.0)
    population_nightlights: float = Field(ge=0.0, le=1.0)
    poi_suitability: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _must_sum_to_one(self) -> RecsysWeights:
        total = (
            self.demand_gap
            + self.policy_spacing_gap
            + self.traffic_corridor
            + self.grid_readiness
            + self.population_nightlights
            + self.poi_suitability
        )
        if not math.isclose(total, 1.0, abs_tol=1e-6):
            raise ValueError(f"recsys_component_weights must sum to 1.0, got {total:.6f}")
        return self


class RecommendedSite(BaseModel):
    """Frozen output contract for every recommended charging site in v2 RecSys."""

    site_id: str = Field(min_length=1)
    lat: float = Field(ge=INDIA_LAT_BOUNDS[0], le=INDIA_LAT_BOUNDS[1])
    lon: float = Field(ge=INDIA_LON_BOUNDS[0], le=INDIA_LON_BOUNDS[1])
    poi_name: str = Field(min_length=1)
    poi_type: str = Field(min_length=1)
    rank: int = Field(ge=1)
    score: float = Field(ge=0.0, le=1.0)
    score_components: dict[str, float]
    reason_codes: list[str]
    charger_mix: dict[str, int]
    kw_total: float = Field(ge=0.0)
    grid_tier: str = Field(min_length=1)
    grid_upgrade_cost_inr: float = Field(ge=0.0)
    total_cost_inr: float = Field(ge=0.0)
    demand_served: float = Field(ge=0.0)
    policy_gap_closed: float = Field(ge=0.0, le=1.0)
    nearest_existing_m: float = Field(ge=0.0)
    confidence: Literal["A", "B", "C"]
    needs_manual_check: bool
    state: str = Field(min_length=1)
    district: str = Field(min_length=1)
    horizon_year: int = Field(ge=2026, le=2050)

    @field_validator("charger_mix")
    @classmethod
    def _validate_charger_mix(cls, val: dict[str, int]) -> dict[str, int]:
        if not val:
            raise ValueError("charger_mix must contain at least one charger type entry")
        for k, cnt in val.items():
            if int(cnt) < 0:
                raise ValueError(f"charger_mix count for '{k}' must be non-negative, got {cnt}")
        if sum(int(v) for v in val.values()) <= 0:
            raise ValueError("charger_mix total unit count must be positive")
        return {str(k): int(v) for k, v in val.items()}

    @field_validator("score_components")
    @classmethod
    def _validate_score_components(cls, val: dict[str, float]) -> dict[str, float]:
        for k, v in val.items():
            if not math.isfinite(float(v)) or float(v) < 0.0 or float(v) > 1.0:
                raise ValueError(f"score_components['{k}'] must be in [0.0, 1.0], got {v}")
        return {str(k): float(v) for k, v in val.items()}

    @model_validator(mode="after")
    def _cost_consistency(self) -> RecommendedSite:
        if self.total_cost_inr + 1e-6 < self.grid_upgrade_cost_inr:
            raise ValueError("total_cost_inr cannot be less than grid_upgrade_cost_inr")
        return self


def _load_yaml_dict(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    if not isinstance(raw, dict):
        raise ValueError(f"Expected YAML mapping in {path}")
    return raw


def load_recsys_policy(config_path: Path | None = None) -> PolicyRecsysConfig:
    """Load and validate v2 policy/spacing/cost benchmark sections from `config/policy.yaml`."""
    path = config_path or (REPO_ROOT / "config" / "policy.yaml")
    data = _load_yaml_dict(path)
    return PolicyRecsysConfig.model_validate(data)


def load_recsys_weights(config_path: Path | None = None) -> RecsysWeights:
    """Load and validate `recsys_component_weights` from `config/weights.yaml`."""
    path = config_path or (REPO_ROOT / "config" / "weights.yaml")
    data = _load_yaml_dict(path)
    if "recsys_component_weights" not in data:
        raise KeyError(f"Missing 'recsys_component_weights' section in {path}")
    return RecsysWeights.model_validate(data["recsys_component_weights"])


class ScoringBlendConfig(BaseModel):
    ahp_weight_share: float = Field(ge=0.0, le=1.0)
    entropy_weight_share: float = Field(ge=0.0, le=1.0)
    operator_prior_weight: float = Field(ge=0.0, le=0.15)
    ahp_max_consistency_ratio: float = Field(gt=0.0, le=0.2)

    @model_validator(mode="after")
    def _blend_sum_one(self) -> ScoringBlendConfig:
        if not math.isclose(self.ahp_weight_share + self.entropy_weight_share, 1.0, abs_tol=1e-6):
            raise ValueError("ahp_weight_share + entropy_weight_share must equal 1.0")
        return self


class RegionalWeightVector(BaseModel):
    demand_served_potential: float = Field(ge=0.0, le=1.0)
    gap_relief: float = Field(ge=0.0, le=1.0)
    policy_gap_closed: float = Field(ge=0.0, le=1.0)
    traffic_exposure: float = Field(ge=0.0, le=1.0)
    dwell_suitability: float = Field(ge=0.0, le=1.0)
    grid_readiness: float = Field(ge=0.0, le=1.0)
    site_accessibility: float = Field(ge=0.0, le=1.0)
    operator_prior: float = Field(ge=0.0, le=0.15)

    @model_validator(mode="after")
    def _sum_to_one(self) -> RegionalWeightVector:
        tot = (
            self.demand_served_potential
            + self.gap_relief
            + self.policy_gap_closed
            + self.traffic_exposure
            + self.dwell_suitability
            + self.grid_readiness
            + self.site_accessibility
            + self.operator_prior
        )
        if not math.isclose(tot, 1.0, abs_tol=1e-6):
            raise ValueError(f"Regional scoring weights must sum to 1.0, got {tot:.6f}")
        return self


class ScoringWeightsV2Config(BaseModel):
    scoring_criteria_v2: list[str]
    scoring_blend: ScoringBlendConfig
    ahp_pairwise_matrices: dict[str, list[list[float]]]
    region_scoring_weights: dict[str, RegionalWeightVector]


def load_demand_weights(config_path: Path | None = None) -> DemandDisaggregationWeights:
    """Load and validate `demand_disaggregation_weights` from `config/weights.yaml`."""
    path = config_path or (REPO_ROOT / "config" / "weights.yaml")
    data = _load_yaml_dict(path)
    if "demand_disaggregation_weights" not in data:
        raise KeyError(f"Missing 'demand_disaggregation_weights' section in {path}")
    return DemandDisaggregationWeights.model_validate(data["demand_disaggregation_weights"])


def load_scoring_weights_v2(config_path: Path | None = None) -> ScoringWeightsV2Config:
    """Load and validate Phase 4 AHP matrices, blend ratios, and regional weights."""
    path = config_path or (REPO_ROOT / "config" / "weights.yaml")
    data = _load_yaml_dict(path)
    return ScoringWeightsV2Config.model_validate(data)
