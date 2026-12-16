"""FastAPI routers for Phase 7 auth, core data, workflow, MHI, and data quality endpoints."""

from __future__ import annotations

import html
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from api import services
from api.auth import AuthUser
from api.deps import get_current_user, require_roles
from api.schemas import (
    AllocationCreateRequest,
    AllocationOut,
    BudgetPoolCreateRequest,
    BudgetPoolOut,
    CreateUserRequest,
    DataQualityResponse,
    DprSiteExportOut,
    EVSummaryResponse,
    LoginRequest,
    MHIProposalsResponse,
    ProposalCreateRequest,
    ProposalGenerateRequest,
    ProposalOut,
    ProposalUpdateRequest,
    RecommendRunRequest,
    RecommendRunResponse,
    RefreshRequest,
    SiteCreateRequest,
    SiteOut,
    SiteStatusUpdateRequest,
    StateAllocationResponse,
    StationListResponse,
    StationOut,
    TokenResponse,
    UpdateUserRequest,
    UserOut,
)
from evplan.recsys.schemas import RecommendedSite

router = APIRouter()


@router.post("/auth/login", response_model=TokenResponse, tags=["Auth"])
def login(req: LoginRequest) -> TokenResponse:
    return services.authenticate_user(req.email, req.password)


@router.post("/auth/refresh", response_model=TokenResponse, tags=["Auth"])
def refresh(req: RefreshRequest) -> TokenResponse:
    return services.refresh_tokens(req.refresh_token)


@router.get("/admin/users", response_model=list[UserOut], tags=["Admin"])
def admin_list_users(
    user: Annotated[AuthUser, Depends(require_roles("admin"))],
) -> list[UserOut]:
    return services.list_users(user)


@router.post("/admin/users", response_model=UserOut, status_code=201, tags=["Admin"])
def admin_create_user(
    req: CreateUserRequest,
    user: Annotated[AuthUser, Depends(require_roles("admin"))],
) -> UserOut:
    return services.create_user(user, req)


@router.patch("/admin/users/{target_user_id}", response_model=UserOut, tags=["Admin"])
def admin_update_user(
    target_user_id: str,
    req: UpdateUserRequest,
    user: Annotated[AuthUser, Depends(require_roles("admin"))],
) -> UserOut:
    return services.update_user(user, target_user_id, req)


@router.get(
    "/stations",
    response_model=StationListResponse | dict[str, Any],
    tags=["Core Data"],
)
def get_stations(
    bbox: str | None = Query(
        default=None, description="Bounding box: min_lon,min_lat,max_lon,max_lat"
    ),
    state: str | None = Query(default=None, description="State ID, ISO code, or name"),
    district: str | None = Query(default=None, description="District ID or name"),
    status: str | None = Query(default="active"),
    format: Literal["json", "geojson"] = Query(default="json"),
    limit: int = Query(default=100, ge=1, le=5000),
    offset: int = Query(default=0, ge=0),
) -> StationListResponse | dict[str, Any]:
    return services.list_stations_query(
        bbox=bbox,
        state=state,
        district=district,
        status_filter=status,
        limit=limit,
        offset=offset,
        as_geojson=(format == "geojson"),
    )


@router.get("/stations/{station_id}", response_model=StationOut, tags=["Core Data"])
def get_station_by_id(station_id: str) -> StationOut:
    return services.get_station_detail(station_id)


@router.get("/ev/summary", response_model=EVSummaryResponse, tags=["Core Data"])
def get_ev_summary(
    state: str | None = Query(default=None),
    district: str | None = Query(default=None),
) -> EVSummaryResponse:
    return services.get_ev_summary(state=state, district=district)


@router.get("/proposals", response_model=list[ProposalOut], tags=["Proposals"])
def get_proposals(user: Annotated[AuthUser, Depends(get_current_user)]) -> list[ProposalOut]:
    return services.list_proposals(user)


@router.post("/proposals", response_model=ProposalOut, status_code=201, tags=["Proposals"])
def create_proposal(
    req: ProposalCreateRequest,
    user: Annotated[AuthUser, Depends(require_roles("state", "admin"))],
    state_id: str | None = Query(default=None, description="Optional override for admin only"),
) -> ProposalOut:
    return services.create_proposal(user, req, state_id_override=state_id)


@router.post("/proposals/generate", response_model=ProposalOut, status_code=201, tags=["Proposals"])
def post_generate_proposal(
    req: ProposalGenerateRequest,
    user: Annotated[AuthUser, Depends(require_roles("state", "admin"))],
    state_id: str | None = Query(default=None, description="Optional override for admin only"),
) -> ProposalOut:
    return services.generate_proposal(user, req, state_id_override=state_id)


@router.get("/proposals/{proposal_id}", response_model=ProposalOut, tags=["Proposals"])
def get_proposal_by_id(
    proposal_id: str,
    user: Annotated[AuthUser, Depends(get_current_user)],
) -> ProposalOut:
    return services.get_proposal(user, proposal_id)


@router.patch("/proposals/{proposal_id}", response_model=ProposalOut, tags=["Proposals"])
def patch_proposal(
    proposal_id: str,
    req: ProposalUpdateRequest,
    user: Annotated[AuthUser, Depends(require_roles("state", "admin"))],
) -> ProposalOut:
    return services.update_proposal(user, proposal_id, req)


@router.post("/proposals/{proposal_id}/submit", response_model=ProposalOut, tags=["Proposals"])
def post_submit_proposal(
    proposal_id: str,
    user: Annotated[AuthUser, Depends(require_roles("state", "admin"))],
) -> ProposalOut:
    return services.submit_proposal(user, proposal_id)


@router.get("/mhi/proposals", response_model=MHIProposalsResponse, tags=["MHI"])
def get_mhi_proposals(
    user: Annotated[AuthUser, Depends(require_roles("mhi", "admin"))],
) -> MHIProposalsResponse:
    return services.get_mhi_proposals(user)


@router.get("/mhi/budget-pools", response_model=list[BudgetPoolOut], tags=["MHI"])
def get_budget_pools(
    user: Annotated[AuthUser, Depends(require_roles("mhi", "admin"))],
) -> list[BudgetPoolOut]:
    return services.list_budget_pools(user)


@router.post("/mhi/budget-pool", response_model=BudgetPoolOut, status_code=201, tags=["MHI"])
def post_budget_pool(
    req: BudgetPoolCreateRequest,
    user: Annotated[AuthUser, Depends(require_roles("mhi", "admin"))],
) -> BudgetPoolOut:
    return services.create_budget_pool(user, req)


@router.post("/mhi/allocations", response_model=AllocationOut, status_code=201, tags=["MHI"])
def post_allocation(
    req: AllocationCreateRequest,
    user: Annotated[AuthUser, Depends(require_roles("mhi", "admin"))],
) -> AllocationOut:
    return services.create_allocation(user, req)


@router.get("/state/allocation", response_model=StateAllocationResponse, tags=["State Workflow"])
def get_state_allocation(
    user: Annotated[AuthUser, Depends(get_current_user)],
    state_id: str | None = Query(default=None),
) -> StateAllocationResponse:
    return services.get_state_allocation(user, state_id_param=state_id)


@router.get("/sites", response_model=list[SiteOut], tags=["Sites"])
def get_sites(user: Annotated[AuthUser, Depends(get_current_user)]) -> list[SiteOut]:
    return services.list_sites(user)


@router.post("/sites", response_model=SiteOut, status_code=201, tags=["Sites"])
def post_site(
    req: SiteCreateRequest,
    user: Annotated[AuthUser, Depends(require_roles("state", "admin"))],
) -> SiteOut:
    return services.create_site(user, req)


@router.patch("/sites/{site_id}/status", response_model=SiteOut, tags=["Sites"])
def patch_site_status(
    site_id: str,
    req: SiteStatusUpdateRequest,
    user: Annotated[AuthUser, Depends(require_roles("state"))],
) -> SiteOut:
    return services.update_site_status(user, site_id, req)


@router.get("/sites/{site_id}/dpr", tags=["Sites"])
def get_site_dpr(
    site_id: str,
    user: Annotated[AuthUser, Depends(get_current_user)],
) -> FileResponse:
    pdf_path = services.get_site_dpr_path(user, site_id)
    return FileResponse(pdf_path, media_type="application/pdf", filename=pdf_path.name)


@router.get("/data/quality", response_model=DataQualityResponse, tags=["Data Quality"])
def get_data_quality() -> DataQualityResponse:
    return services.get_data_quality_summary()


@router.get("/data/quality/dashboard", response_model=None, tags=["Data Quality"])
def get_data_quality_dashboard_endpoint(
    format: Literal["json", "html"] = Query(default="json"),
) -> dict[str, Any] | HTMLResponse:
    data = services.get_data_quality_dashboard()
    if format == "html":
        rows_src = "".join(
            f"<tr><td>{html.escape(k)}</td><td>{html.escape(str(v.get('file_name', '')))}</td>"
            f"<td>{v.get('row_count', 0)}</td><td>{v.get('age_hours', '')} h</td></tr>"
            for k, v in data["freshness_per_source"].items()
        )
        rows_cnt = "".join(
            f"<tr><td>{html.escape(k)}</td><td>{v:,}</td></tr>"
            for k, v in data["core_row_counts"].items()
        )
        rows_q = "".join(
            f"<tr><td>{html.escape(k)}</td><td>{v:,}</td></tr>"
            for k, v in data["quarantine"].get("by_reason", {}).items()
        )
        rows_st = "".join(
            f"<tr><td>{html.escape(k)}</td><td>{v:,}</td></tr>"
            for k, v in data["station_status_and_changes"].get("by_status", {}).items()
        )
        page = (
            "<!doctype html><html><head><meta charset='utf-8'><title>URJA-X Data Quality Dashboard</title>"
            "<style>body{font-family:system-ui,sans-serif;background:#0b1220;color:#e2e8f0;padding:24px}"
            "table{border-collapse:collapse;width:100%;margin-bottom:20px}th,td{border:1px solid #334155;padding:6px 10px;text-align:left}"
            "th{background:#1e293b}h1,h2{color:#38bdf8}</style></head><body>"
            "<h1>URJA-X Data Quality Dashboard</h1>"
            f"<p>Generated: {html.escape(str(data.get('generated_at')))} | Report: {html.escape(str(data.get('report_path')))}</p>"
            f"<h2>Last Refresh per Source</h2><table><tr><th>Source</th><th>File</th><th>Rows</th><th>Age</th></tr>{rows_src}</table>"
            f"<h2>Core Table Row Counts</h2><table><tr><th>Table / MV</th><th>Rows</th></tr>{rows_cnt}</table>"
            f"<h2>Quarantine Reasons (Total: {data['quarantine'].get('total', 0)})</h2><table><tr><th>Reason</th><th>Rows</th></tr>{rows_q}</table>"
            f"<h2>Stations by Status</h2><table><tr><th>Status</th><th>Count</th></tr>{rows_st}</table>"
            "</body></html>"
        )
        return HTMLResponse(page)
    return data


@router.post("/recommend/run", response_model=RecommendRunResponse, tags=["RecSys v2"])
def post_recommend_run(req: RecommendRunRequest) -> RecommendRunResponse:
    """Trigger Compliance-First + Efficiency Optimizer v2 run for a state & budget."""
    return services.trigger_recommendation_run(req)


@router.get("/recommend/{run_id}", response_model=list[RecommendedSite], tags=["RecSys v2"])
def get_recommend_run(run_id: str) -> list[RecommendedSite]:
    """Return ordered list of `RecommendedSite` rows for `run_id`."""
    return services.list_recommendation_sites(run_id)


@router.get("/recommend/{run_id}/export", response_model=None, tags=["RecSys v2"])
def export_recommend_run(
    run_id: str,
    fmt: Literal["csv", "geojson", "dpr"] = Query(default="geojson"),
) -> Response | list[DprSiteExportOut] | dict[str, Any]:
    """Export DPR-ready site recommendations as CSV, GeoJSON, or DPR JSON."""
    payload, media = services.export_recommendation_run(run_id, fmt)
    if fmt == "csv":
        return Response(
            content=str(payload),
            media_type=media,
            headers={"Content-Disposition": f'attachment; filename="{run_id}_dpr.csv"'},
        )
    if fmt == "geojson":
        return JSONResponse(content=payload, media_type=media)
    return payload  # type: ignore[return-value]


@router.get("/gaps/{state}", tags=["RecSys v2"])
def get_state_gaps_endpoint(
    state: str,
    horizon: int = Query(default=2030, ge=2026, le=2050),
    limit: int = Query(default=1200, ge=10, le=5000),
) -> dict[str, Any]:
    """Return `demand_hexes`, `gap_hexes`, and `policy_gaps` GeoJSON layers for `{state}`."""
    return services.get_state_gaps_service(state, horizon_year=horizon, limit=limit)


@router.get("/compliance/{state}", tags=["RecSys v2"])
def get_state_compliance_endpoint(state: str) -> dict[str, Any]:
    """Return MoP / PM E-DRIVE policy compliance scorecard for `{state}`."""
    return services.get_state_compliance_service(state)

