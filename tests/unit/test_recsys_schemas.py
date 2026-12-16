"""Unit tests for v2 Charger Site Recommendation Engine schemas and YAML contracts."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from evplan.config.loader import load_config
from evplan.recsys import (
    DecaySpec,
    RecommendedSite,
    RecsysWeights,
    load_recsys_policy,
    load_recsys_weights,
)


def _valid_site_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "site_id": "CAND_MH_PUNE_0001",
        "lat": 18.5204,
        "lon": 73.8567,
        "poi_name": "Shivajinagar BPCL Fuel Station",
        "poi_type": "fuel_pump",
        "rank": 1,
        "score": 0.87,
        "score_components": {
            "demand_gap": 0.91,
            "policy_spacing_gap": 0.85,
            "traffic_corridor": 0.80,
            "grid_readiness": 0.90,
            "population_nightlights": 0.88,
            "poi_suitability": 0.82,
        },
        "reason_codes": ["HIGH_DEMAND_DEFICIT", "GRID_WITHIN_500M"],
        "charger_mix": {"AC_7_4": 2, "DC_60": 2},
        "kw_total": 134.8,
        "grid_tier": "tier_2_150kw",
        "grid_upgrade_cost_inr": 1900000.0,
        "total_cost_inr": 3180000.0,
        "demand_served": 1120.5,
        "policy_gap_closed": 0.24,
        "nearest_existing_m": 1450.0,
        "confidence": "A",
        "needs_manual_check": False,
        "state": "Maharashtra",
        "district": "Pune",
        "horizon_year": 2030,
    }
    payload.update(overrides)
    return payload


def test_load_recsys_policy_and_weights_from_repo_configs() -> None:
    policy = load_recsys_policy()
    assert policy.policy_references.mop_evci_guidelines.date == "2024-09-17"
    assert policy.policy_references.pm_edrive_evpcs.gazette == "S.O. 4259(E)"
    assert policy.spacing_rules.urban_grid_km == 3.0
    assert policy.spacing_rules.urban_grid_km_2030 == 1.0
    assert policy.spacing_rules.highway_spacing_km == 25.0
    assert policy.spacing_rules.highway_spacing_km_target == 20.0
    assert policy.spacing_rules.heavy_duty_spacing_km == 100.0
    assert policy.spacing_rules.hex_resolution == 8
    assert policy.pm_edrive_charger_specs.total_charger_target == 72300
    assert policy.pm_edrive_charger_specs.min_power_kw.e4w == 50.0
    assert policy.cost_benchmarks.upstream_station_upgrade_inr.up_to_50_kw == 604000.0
    assert {"LEV_AC_3_3", "AC_7_4", "DC_30", "DC_60", "DC_120", "HD_DC_240"} <= set(
        policy.decay_by_charger_type.keys()
    )

    weights = load_recsys_weights()
    total = (
        weights.demand_gap
        + weights.policy_spacing_gap
        + weights.traffic_corridor
        + weights.grid_readiness
        + weights.population_nightlights
        + weights.poi_suitability
    )
    assert math.isclose(total, 1.0, abs_tol=1e-6)


def test_legacy_run_config_unaffected_and_run_id_preserved() -> None:
    cfg = load_config()
    assert cfg.run_id
    assert cfg.policy.alpha == 1.0
    assert cfg.weights.lambda_blend == 0.5


def test_weights_validator_rejects_non_unit_sum() -> None:
    with pytest.raises(ValidationError):
        RecsysWeights(
            demand_gap=0.50,
            policy_spacing_gap=0.25,
            traffic_corridor=0.15,
            grid_readiness=0.15,
            population_nightlights=0.10,
            poi_suitability=0.05,
        )


def test_decay_validator_requires_tau1_greater_than_tau0() -> None:
    with pytest.raises(ValidationError):
        DecaySpec(family="linear", tau0_km=5.0, tau1_km=5.0)


def test_recommended_site_contract_and_guards() -> None:
    site = RecommendedSite.model_validate(_valid_site_payload())
    assert site.site_id == "CAND_MH_PUNE_0001"
    assert site.confidence == "A"
    assert site.horizon_year == 2030

    with pytest.raises(ValidationError):
        RecommendedSite.model_validate(_valid_site_payload(lat=0.0, lon=0.0))

    with pytest.raises(ValidationError):
        RecommendedSite.model_validate(_valid_site_payload(confidence="D"))

    with pytest.raises(ValidationError):
        RecommendedSite.model_validate(_valid_site_payload(charger_mix={"AC_7_4": 0}))

    with pytest.raises(ValidationError):
        RecommendedSite.model_validate(
            _valid_site_payload(grid_upgrade_cost_inr=2000000.0, total_cost_inr=1500000.0)
        )

    with pytest.raises(ValidationError):
        RecommendedSite.model_validate(_valid_site_payload(score_components={"demand_gap": 1.25}))
