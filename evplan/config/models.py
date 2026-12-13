"""Pydantic configuration schemas (IMPLEMENTATION_GUIDELINES §3, METHODOLOGY §1-11)."""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class VehicleParamConfig(BaseModel):
    """Parameters for a single vehicle category (METHODOLOGY §3.1, DATA_DICTIONARY D13)."""

    daily_km: float = Field(gt=0)
    daily_km_cv: float = Field(ge=0)
    kwh_per_km: float = Field(gt=0)
    kwh_per_km_cv: float = Field(ge=0)
    charge_eff: float = Field(gt=0, le=1.0)
    group: Literal["LEV", "LMV", "HD"]
    session_energy_kwh: float = Field(gt=0)
    home_share_prior: float = Field(ge=0, le=1.0)
    home_energy_share: float = Field(ge=0, le=1.0)


class DemandConfig(BaseModel):
    """Demand and queue-safe capacity parameters (METHODOLOGY §3)."""

    kappa_day: float = Field(ge=1.0)
    phi_pk: float = Field(gt=0, le=1.0)
    eps_wait: float = Field(gt=0, lt=1.0)
    n_ref: int = Field(ge=1)
    existing_uptime_default: float = Field(gt=0, le=1.0)
    survival_default: float = Field(gt=0, le=1.0)
    forecast_sigma_f: float = Field(ge=0)
    design_year_blend_lambda_f: float = Field(ge=0, le=1.0)
    vehicle_params: dict[str, VehicleParamConfig]


class DecayThresholdConfig(BaseModel):
    """Travel-time thresholds (tau0 full credit, tau1 zero credit) in minutes."""

    tau0_min: float = Field(ge=0)
    tau1_min: float = Field(gt=0)


class SpatialConfig(BaseModel):
    """Spatial representation, road speed, and accessibility parameters (METHODOLOGY §4-5)."""

    crs_storage: str
    crs_metric: str
    h3_resolution: int = Field(ge=5, le=11)
    decay_family: Literal["linear", "exponential", "gaussian"]
    decay_thresholds: dict[str, DecayThresholdConfig]
    congestion_multiplier: float = Field(gt=0, le=1.5)
    road_speeds_kph: dict[str, float]
    min_candidate_spacing_m: float = Field(ge=0)
    dedup_distance_m: float = Field(ge=0)
    dedup_name_score_min: float = Field(ge=0, le=100.0)
    theta_acc: float = Field(gt=0)
    theta_underserved: float = Field(ge=0)
    gap_cap_eps: float = Field(ge=0, le=1.0)
    gap_cov_theta: float = Field(ge=0, le=1.0)
    downscale_model: Literal["pop_proportional", "log_linear", "gbm"]
    dirichlet_concentration_xi: float = Field(gt=0)


class ParamsConfig(BaseModel):
    """Top-level params.yaml model."""

    seed: int
    base_year: int
    design_year: int
    demand: DemandConfig
    spatial: SpatialConfig


class ChargerTypeSpec(BaseModel):
    """Charger type specification (METHODOLOGY §3.2, DATA_DICTIONARY D13)."""

    power_kw: float = Field(gt=0)
    eta: float = Field(gt=0, le=1.0)
    connector: str
    compatible_groups: list[Literal["LEV", "LMV", "HD"]]
    max_units_per_site: int = Field(ge=1)


class ChargerTypesConfig(BaseModel):
    """Top-level charger_types.yaml model."""

    groups: dict[Literal["LEV", "LMV", "HD"], list[str]]
    charger_types: dict[str, ChargerTypeSpec]


class EquipmentCostSpec(BaseModel):
    """Equipment and installation cost specification (METHODOLOGY §11)."""

    unit_cost_inr: float = Field(ge=0)
    unit_cost_sigma: float = Field(ge=0)
    install_inr: float = Field(ge=0)


class GridTierSpec(BaseModel):
    """Grid connection tier specification (METHODOLOGY §11, DATA_DICTIONARY D12)."""

    tier: int = Field(ge=0)
    kva_cap: float = Field(ge=0)
    kw_cap: float = Field(ge=0)
    fixed_inr: float = Field(ge=0)
    per_km_inr: float = Field(ge=0)
    transformer_inr: float = Field(ge=0)
    sigma: float = Field(ge=0)


class SiteCostSpec(BaseModel):
    """Civil, land, and commissioning costs by parcel type."""

    civil_inr: float = Field(ge=0)
    land_inr: float = Field(ge=0)
    comm_inr: float = Field(ge=0)
    sigma: float = Field(ge=0)


class CostsConfig(BaseModel):
    """Top-level costs.yaml model."""

    equipment_costs: dict[str, EquipmentCostSpec]
    grid_tiers: list[GridTierSpec]
    site_costs: dict[str, SiteCostSpec]
    unknown_grid_sigma_multiplier: float = Field(ge=1.0)
    min_grid_feasibility_prob: float = Field(ge=0, le=1.0)


class ScenarioMultiplier(BaseModel):
    """Single scenario demand and cost multipliers."""

    fleet_growth_multiplier: float = Field(gt=0)
    cost_multiplier: float = Field(gt=0)


class ScenariosConfig(BaseModel):
    """Top-level scenarios.yaml model (METHODOLOGY §9)."""

    default_scenario: str
    scenarios: dict[str, ScenarioMultiplier]
    n_lhs_draws: int = Field(ge=10)
    saa_scenarios: int = Field(ge=1)
    cvar_beta: float = Field(gt=0, lt=1.0)
    cvar_lambda_r: float = Field(ge=0, le=1.0)


class SolverConfig(BaseModel):
    """Top-level solver.yaml model (OPTIMISATION_SPECIFICATION §6)."""

    primary_solver: str
    crosscheck_solver: str
    mip_gap: float = Field(ge=0, le=1.0)
    threads: int = Field(ge=1)
    lexicographic_rel_tol: float = Field(ge=0, le=1.0)
    reconciliation_max_rounds: int = Field(ge=1)
    time_limits_s: dict[str, float]
    sa_params: dict[str, float]
    ga_params: dict[str, float]


class PolicyConfig(BaseModel):
    """Top-level policy.yaml model (METHODOLOGY §6.3, §7, §8)."""

    alpha: float = Field(ge=0)
    eps_cov: float = Field(ge=0, le=1.0)
    eps_eq: float = Field(ge=0, le=1.0)
    cov_slack_penalty: float = Field(ge=0)
    state_min_budget_inr: float = Field(ge=0)
    state_max_share: float = Field(gt=0, le=1.0)
    city_min_budget_inr: float = Field(ge=0)
    objective_policy: Literal["lexicographic", "weighted_sum", "augmecon"]
    atkinson_epsilon: float = Field(gt=0, lt=1.0)


class WeightsAcceptanceConfig(BaseModel):
    """Pre-registered acceptance thresholds (EXPERIMENTS §4, §8)."""

    easy_spearman_min: float = Field(ge=0, le=1.0)
    a2_max_gap_pct: float = Field(ge=0)
    stability_tau_min: float = Field(ge=0, le=1.0)
    top5_retention_min: float = Field(ge=0, le=1.0)
    b3_max_pp_shift: float = Field(ge=0)
    b4_site_retention_min: float = Field(ge=0, le=1.0)
    scrambled_max_min_ratio: float = Field(ge=1.0)


class WeightsConfig(BaseModel):
    """Top-level weights.yaml model (METHODOLOGY §10.1)."""

    criteria_order: list[str]
    ranks_by_setting: dict[str, dict[str, int]]
    delta_half_width: float = Field(ge=0, le=1.0)
    lambda_blend: float = Field(ge=0, le=1.0)
    lambda_candidates: list[float]
    acceptance_thresholds: WeightsAcceptanceConfig


class DataSourcesConfig(BaseModel):
    """Workspace dataset and output directory paths."""

    vahan_master_csv: str
    vahan_yearly_csv: str
    vahan_state_totals_csv: str
    vahan_rto_mapping_csv: str
    chargers_csv: str
    population_tif: str
    nightlights_tif: str
    roads_pbf: str
    highways_gpkg: str
    nh_gpkg: str
    corridors_gpkg: str
    pois_gpkg: str
    electricity_points_csv: str
    electricity_lines_geojson: str
    traffic_csv: str
    admin_boundaries_dir: str
    snapshots_dir: str
    quality_reports_dir: str
    experiments_results_dir: str
    fixtures_dir: str
    forecast_artifacts_dir: str = "forecast_engine/artifacts"


class RunConfig(BaseSettings):
    """Unified run configuration hashed deterministically into run_id."""

    model_config = SettingsConfigDict(
        env_prefix="EVPLAN_",
        env_nested_delimiter="__",
        extra="ignore",
    )

    params: ParamsConfig
    charger_types: ChargerTypesConfig
    costs: CostsConfig
    scenarios: ScenariosConfig
    solver: SolverConfig
    policy: PolicyConfig
    weights: WeightsConfig
    data_sources: DataSourcesConfig

    @computed_field  # type: ignore[prop-decorator]
    @property
    def run_id(self) -> str:
        """Deterministic SHA-256 prefix over canonical JSON serialization of all settings."""
        payload = self.model_dump(mode="json", exclude={"run_id"})
        if isinstance(payload.get("data_sources"), dict):
            payload["data_sources"].pop("forecast_artifacts_dir", None)
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
