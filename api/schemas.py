"""Pydantic request and response models for Phase 7 URJA-X FastAPI endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    email: str = Field(min_length=3)
    password: str = Field(min_length=1)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=10)


class UserOut(BaseModel):
    user_id: str
    email: str
    role: Literal["state", "mhi", "admin"]
    state_id: str | None = None
    full_name: str | None = None
    is_active: bool = True


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    user: UserOut


class CreateUserRequest(BaseModel):
    email: str = Field(min_length=3)
    password: str = Field(min_length=6)
    role: Literal["state", "mhi", "admin"]
    state_id: str | None = None
    full_name: str | None = None


class UpdateUserRequest(BaseModel):
    role: Literal["state", "mhi", "admin"] | None = None
    state_id: str | None = None
    full_name: str | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=6)


class ChargerUnitOut(BaseModel):
    unit_id: str
    connector_type: str | None = None
    charger_rating_kw: float | None = None
    connector_rating_kw: float | None = None
    connector_count: int = 1


class StationOut(BaseModel):
    station_id: str
    name: str
    operator_id: str | None = None
    operator_name: str | None = None
    ownership: str | None = None
    address_text: str | None = None
    city_village: str | None = None
    state_id: str | None = None
    state_name: str | None = None
    state_code: str | None = None
    district_id: str | None = None
    district_name: str | None = None
    latitude: float
    longitude: float
    source: str
    status: str
    missed_refreshes: int = 0
    geocode_quality: str | None = None
    unit_count: int = 0
    connector_count_total: int = 0
    total_kw: float = 0.0
    units: list[ChargerUnitOut] = Field(default_factory=list)


class StationListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    stations: list[StationOut]


class EVCategoryTotal(BaseModel):
    category: str
    ev_count: int


class EVDistrictSummaryRow(BaseModel):
    state_id: str
    state_name: str
    district_id: str | None = None
    district_name: str
    is_unmapped: bool
    category: str
    ev_count: int
    station_count: int = 0
    total_kw: float = 0.0
    evs_per_station: float | None = None


class EVSummaryResponse(BaseModel):
    state_filter: str | None = None
    district_filter: str | None = None
    total_evs: int
    by_category: list[EVCategoryTotal]
    rows: list[EVDistrictSummaryRow]


class ProposalCreateRequest(BaseModel):
    fiscal_year: str = Field(min_length=4, max_length=16)
    requested_amount: float = Field(ge=0)
    payload: dict[str, Any] = Field(default_factory=dict)
    auto_generate: bool = False
    scenario: Literal["low", "base", "high"] = "base"
    alpha: float = Field(ge=0.0, le=5.0, default=1.0)


class ProposalGenerateRequest(BaseModel):
    fiscal_year: str = Field(min_length=4, max_length=16, default="2026-27")
    requested_amount: float = Field(gt=0)
    scenario: Literal["low", "base", "high"] = "base"
    alpha: float = Field(ge=0.0, le=5.0, default=1.0)


class ProposalUpdateRequest(BaseModel):
    fiscal_year: str | None = Field(default=None, min_length=4, max_length=16)
    requested_amount: float | None = Field(default=None, ge=0)
    payload: dict[str, Any] | None = None


class ProposalOut(BaseModel):
    proposal_id: str
    state_id: str
    state_name: str | None = None
    fiscal_year: str
    requested_amount: float
    status: Literal["draft", "submitted", "under_review", "accepted", "rejected"]
    payload: dict[str, Any]
    submitted_by: str | None = None
    submitted_at: datetime | None = None
    updated_at: datetime | None = None


class MHIStateProposalSummary(BaseModel):
    state_id: str
    state_name: str
    state_code: str | None = None
    proposal_count: int
    total_requested_amount: float
    by_status: dict[str, int]


class MHIProposalsResponse(BaseModel):
    total_proposals: int
    total_requested_amount: float
    by_state: list[MHIStateProposalSummary]
    proposals: list[ProposalOut]


class BudgetPoolCreateRequest(BaseModel):
    fiscal_year: str = Field(min_length=4, max_length=16)
    total_amount: float = Field(ge=0)


class BudgetPoolOut(BaseModel):
    pool_id: str
    fiscal_year: str
    total_amount: float
    entered_by: str | None = None
    entered_at: datetime


class AllocationCreateRequest(BaseModel):
    pool_id: str
    proposal_id: str | None = None
    state_id: str
    approved_amount: float = Field(ge=0)


class AllocationOut(BaseModel):
    allocation_id: str
    pool_id: str
    proposal_id: str | None = None
    state_id: str
    state_name: str | None = None
    fiscal_year: str | None = None
    approved_amount: float
    allocated_by: str | None = None
    allocated_at: datetime
    shortlist_job_id: str | None = None


class StateAllocationResponse(BaseModel):
    state_id: str
    state_name: str | None = None
    total_approved_amount: float
    allocations: list[AllocationOut]


class SiteCreateRequest(BaseModel):
    allocation_id: str
    candidate_id: str | None = None
    latitude: float = Field(ge=6.0, le=38.0)
    longitude: float = Field(ge=68.0, le=98.0)
    status: Literal["shortlisted", "approved", "under_construction", "completed"] = "shortlisted"


class SiteStatusUpdateRequest(BaseModel):
    status: Literal["shortlisted", "approved", "under_construction", "completed"]
    station_name: str | None = None


class SiteOut(BaseModel):
    site_id: str
    allocation_id: str
    state_id: str
    candidate_id: str | None = None
    district_id: str | None = None
    site_name: str | None = None
    latitude: float
    longitude: float
    status: str
    estimated_cost_inr: float | None = None
    planned_config: dict[str, Any] = Field(default_factory=dict)
    reasoning_scores: dict[str, Any] = Field(default_factory=dict)
    dpr_path: str | None = None
    completed_at: datetime | None = None
    completed_by: str | None = None
    station_id: str | None = None


class DataQualityResponse(BaseModel):
    run_id: str | None = None
    run_at: datetime | None = None
    report_path: str | None = None
    report: dict[str, Any]


class RecommendRunRequest(BaseModel):
    state: str = Field(min_length=1, description="State ID, ISO code (MH), or state name")
    budget: float = Field(gt=0.0, description="Budget in INR")
    horizon: int = Field(default=2030, ge=2026, le=2050)
    scenario: Literal["low", "conservative", "base", "high", "optimistic"] = "base"
    seed: int = Field(default=42, ge=0)
    persist: bool = True


class RecommendRunResponse(BaseModel):
    run_id: str
    state_id: str
    state: str
    horizon_year: int
    scenario: str
    budget_inr: float
    total_spend_inr: float
    stage_a_sites: int
    stage_b_sites: int
    total_sites: int
    uncovered_urban_gaps: int
    uncovered_highway_km: float
    uncovered_hdv_km: float
    pilot_milp_gap: dict[str, Any] | None = None
    runtime_seconds: float


class DprSiteExportOut(BaseModel):
    run_id: str
    rank: int
    site_id: str
    poi_name: str
    poi_type: str
    lat: float
    lon: float
    address_text: str
    state: str
    district: str
    horizon_year: int
    charger_mix: dict[str, int]
    kw_total: float
    grid_connection_tier: str
    grid_upgrade_cost_inr: float
    estimated_capex_inr: float
    expected_demand_served_kwh_day: float
    score: float
    policy_gap_closed: float
    nearest_existing_m: float
    confidence: Literal["A", "B", "C"]
    needs_manual_check: bool
    policy_justification: str

