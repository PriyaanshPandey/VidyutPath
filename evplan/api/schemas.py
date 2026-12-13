"""Typed Pydantic request/response schemas for the Urja-X / evplan FastAPI service (API_DESIGN.md)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str
    version: str
    snapshot_id: str
    snapshot_date: str
    n_states: int
    n_existing_stations: int
    n_valid_charger_units: int


class PlanRequest(BaseModel):
    budget_inr_cr: float = Field(gt=0, default=250.0)
    scenario: Literal["low", "base", "high"] = "base"
    alpha: float = Field(ge=0.0, le=5.0, default=1.0)
    state_max_share: float = Field(gt=0.0, le=1.0, default=0.35)
    tier: Literal["REAL", "SYNTH"] = "REAL"
    max_cities_per_state: int = Field(ge=1, le=25, default=15)
    target_year: int = Field(ge=2026, le=2035, default=2026)
    forecast_pathway: Literal["conservative", "base", "optimistic"] = "base"


class PlanSummaryResponse(BaseModel):
    plan_id: str
    run_id: str
    scenario: str
    tier: str
    alpha: float
    target_year: int = 2026
    forecast_pathway: str = "base"
    requested_budget_inr: float
    total_spend_inr: float
    residual_unspent_inr: float
    reconciliation_rounds: int
    n_states: int
    n_funded_states: int
    n_cities: int
    n_open_sites: int
    n_new_chargers: int
    total_added_kwh_day: float
    invariants: dict[str, bool]


class ScenarioCompareRequest(BaseModel):
    budget_inr_cr: float = Field(gt=0, default=250.0)
    scenarios: list[Literal["low", "base", "high"]] = ["low", "base", "high"]
    alphas: list[float] = [0.0, 1.0, 2.0]
    tier: Literal["REAL", "SYNTH"] = "REAL"


class ErrorResponse(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = {}
