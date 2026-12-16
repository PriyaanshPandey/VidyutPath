"""FastAPI application factory wrapping existing `/v1/*` routes and adding `/ux/*`."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlmodel import Session, col, desc, select

from evplan.api.app import create_app
from evplan.api.service import PlannerService
from ux_service.analytics import UXAnalyticsAdapter
from ux_service.auth import (
    AuthenticatedUser,
    authenticate_credentials,
    clear_session_cookie,
    issue_session_cookie,
    require_authenticated,
    require_central_officer,
    require_state_officer,
    resolve_user_from_request,
)
from ux_service.config import (
    OVERRIDE_REASONS,
    ROLE_CENTRAL,
    ROLE_STATE,
    SITE_STATUSES,
    UXSettings,
    load_ux_settings,
    state_iso_code,
)
from ux_service.db import (
    AllocationBatch,
    AuditLog,
    Notification,
    Proposal,
    ProposalVersion,
    SiteOverride,
    SiteTracking,
    StatePlan,
    User,
    compute_doc_hash,
    create_ux_engine,
    record_audit,
    seed_initial_data,
    utc_now_iso,
)


class LoginRequest(BaseModel):
    """Credentials payload for `/ux/auth/login`."""

    username: str
    password: str


class ProposalSaveRequest(BaseModel):
    """Create or update a State EVCI investment proposal."""

    state_code: str
    scope_mode: Literal["ALL_DISTRICTS", "SELECTED_DISTRICTS"] = "ALL_DISTRICTS"
    selected_districts: list[str] = Field(default_factory=list)
    ask_inr_cr: float = Field(gt=0.0)
    narrative_summary: str = ""
    narrative_assumptions: str = ""
    target_year: int = 2026
    scenario: str = "base"


class ProposalReviewRequest(BaseModel):
    """Central officer review action payload."""

    comment: str = ""


class AllocationPreviewRequest(BaseModel):
    """Central officer allocation preview/confirm request."""

    budget_inr_cr: float = Field(gt=0.0, le=50000.0)
    alpha: float = Field(default=1.0, ge=0.0, le=3.0)
    target_year: int = Field(default=2026, ge=2026, le=2035)
    scenario: str = "base"
    respect_proposal_caps: bool = True
    state_overrides_cr: dict[str, float] | None = None
    name: str = "National EVI Tranche"


class StatePlanConfirmRequest(BaseModel):
    """State officer selected districts & candidate sites for execution."""

    selected_districts: list[str] = Field(default_factory=list)
    selected_site_ids: list[str] = Field(default_factory=list)
    target_year: int = 2026
    scenario: str = "base"


class SiteStatusUpdateRequest(BaseModel):
    """Update physical rollout status on a planned charging site."""

    status: str
    notes: str = ""


class OverrideCheckRequest(BaseModel):
    """Spatial & impact preview when replacing an infeasible site."""

    state_code: str
    city_id: str
    district_name: str
    original_site_id: str
    new_lat: float
    new_lon: float
    orig_lat: float
    orig_lon: float
    orig_marginal_kwh: float = 300.0


class OverrideSubmitRequest(OverrideCheckRequest):
    """Commit site relocation or 'Cannot build' replacement with reason category and officer note."""

    reason_category: str = "other"
    reason_note: str = Field(default="Relocated on state map", min_length=3)
    mode: Literal["relocate", "cannot_build"] = "cannot_build"


def _proposal_to_dict(prop: Proposal) -> dict[str, Any]:
    return {
        "id": prop.id,
        "state_code": prop.state_code,
        "iso_code": state_iso_code(prop.state_name, prop.state_code),
        "state_name": prop.state_name,
        "reference_no": prop.reference_no,
        "financial_year": prop.financial_year,
        "status": prop.status,
        "scope_mode": prop.scope_mode,
        "selected_districts": json.loads(prop.selected_districts_json or "[]"),
        "ask_inr_cr": prop.ask_inr_cr,
        "model_need_inr_cr": prop.model_need_inr_cr,
        "narrative_summary": prop.narrative_summary,
        "narrative_assumptions": prop.narrative_assumptions,
        "review_comment": prop.review_comment,
        "target_year": prop.target_year,
        "scenario": prop.scenario,
        "version": prop.version,
        "allocated_inr_cr": prop.allocated_inr_cr,
        "created_by": prop.created_by,
        "created_at": prop.created_at,
        "updated_at": prop.updated_at,
        "submitted_at": prop.submitted_at,
        "outlier_vs_model": (
            prop.ask_inr_cr > prop.model_need_inr_cr * 1.35 if prop.model_need_inr_cr > 0 else False
        ),
    }


def _user_to_dict(user: AuthenticatedUser) -> dict[str, Any]:
    return {
        "username": user.username,
        "role": user.role,
        "state_code": user.state_code,
        "iso_code": (
            state_iso_code(user.state_name or "", user.state_code or "")
            if user.state_code
            else None
        ),
        "state_name": user.state_name,
        "display_name": user.display_name,
        "designation": user.designation,
    }


def create_ux_app(
    *,
    root_dir: Path | None = None,
    tier: Literal["SYNTH", "REAL"] = "REAL",
    settings: UXSettings | None = None,
) -> FastAPI:
    """Create the unified FastAPI app with existing `/v1/*` routes and additive `/ux/*` routes."""
    cfg_ux = settings or load_ux_settings(root_dir=root_dir)
    app = create_app(root_dir=root_dir or cfg_ux.root_dir, tier=tier)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    planner: PlannerService = app.state.service
    adapter = UXAnalyticsAdapter(planner)
    engine = create_ux_engine(cfg_ux.db_path)

    # Seed default central + 36 state accounts synchronously
    meta = adapter.get_meta()
    st_pairs = [(s["state_code"], s["state_name"]) for s in meta["states"]]
    st_df = adapter._compute_state_metrics_df(2026, "base")
    needs_map = dict(
        zip(
            st_df["state_code"].astype(str),
            st_df["cost_to_close_inr_cr"].astype(float),
            strict=False,
        )
    )
    seed_initial_data(engine, st_pairs, needs_map)

    app.state.ux_settings = cfg_ux
    app.state.ux_adapter = adapter
    app.state.ux_engine = engine

    router = APIRouter(prefix="/ux", tags=["ux"])

    @router.get("/meta")
    def ux_meta() -> dict[str, Any]:
        return adapter.get_meta()

    @router.get("/summary")
    def ux_summary(
        level: Literal["national", "state", "district"] = "national",
        id: str | None = Query(default=None),
        year: int = Query(default=2026, ge=2026, le=2035),
        scenario: str = Query(default="base"),
    ) -> dict[str, Any]:
        try:
            return adapter.get_summary(level=level, entity_id=id, year=year, scenario=scenario)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.get("/geo/state")
    def ux_geo_state(
        year: int = Query(default=2026, ge=2026, le=2035),
        scenario: str = Query(default="base"),
    ) -> dict[str, Any]:
        return adapter.get_states_geo(year=year, scenario=scenario)

    @router.get("/geo/district")
    def ux_geo_district(
        state_code: str = Query(...),
        year: int = Query(default=2026, ge=2026, le=2035),
        scenario: str = Query(default="base"),
    ) -> dict[str, Any]:
        return adapter.get_districts_geo(state_code=state_code, year=year, scenario=scenario)

    @router.get("/layers/chargers")
    def ux_chargers(
        state_code: str | None = Query(default=None),
        limit: int = Query(default=35000, ge=100, le=50000),
    ) -> dict[str, Any]:
        return adapter.get_chargers_geojson(state_code=state_code, limit=limit)

    @router.get("/layers/policy-gaps")
    def ux_policy_gaps(
        state_code: str = Query(...),
    ) -> dict[str, Any]:
        return adapter.get_policy_gaps_geojson(state_code=state_code)

    @router.get("/strategy-metrics")
    def ux_strategy_metrics(
        level: Literal["national", "state", "district"] = "national",
        id: str | None = Query(default=None),
        scenario: str = Query(default="base"),
    ) -> dict[str, Any]:
        try:
            return adapter.get_strategy_metrics(level=level, entity_id=id, scenario=scenario)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/sync", status_code=status.HTTP_202_ACCEPTED)
    def ux_sync_stub() -> dict[str, Any]:
        return {
            "status": "accepted",
            "enabled": False,
            "message": "Connector not yet enabled",
            "stages": ["Fetch", "Validate", "Deduplicate", "Recompute"],
            "last_sync": adapter._last_sync_iso,
        }

    # --- Auth routes ---
    @router.get("/auth/me")
    def ux_auth_me(request: Request, response: Response) -> dict[str, Any]:
        principal = resolve_user_from_request(request, cfg_ux)
        if principal is None:
            return {
                "authenticated": False,
                "user": None,
                "demo_mode": cfg_ux.demo_mode,
            }
        # Sliding idle refresh if user exists
        with Session(engine) as session:
            db_u = session.exec(select(User).where(User.username == principal.username)).first()
            if db_u is not None:
                issue_session_cookie(response, db_u, cfg_ux)
        return {
            "authenticated": True,
            "user": _user_to_dict(principal),
            "demo_mode": cfg_ux.demo_mode,
        }

    @router.get("/auth/demo-accounts")
    def ux_demo_accounts() -> dict[str, Any]:
        if not cfg_ux.demo_mode:
            raise HTTPException(status_code=404, detail="Demo mode is disabled")
        with Session(engine) as session:
            users = session.exec(select(User).where(User.active)).all()

        accounts: list[dict[str, Any]] = []
        central = next((u for u in users if u.role == ROLE_CENTRAL), None)
        if central is not None:
            accounts.append(
                {
                    "username": central.username,
                    "role": ROLE_CENTRAL,
                    "state_code": None,
                    "iso_code": "IN",
                    "label": "Central Government Officer (MHI / ICAT)",
                    "hint": "All-India Console: Review Proposals, Allocate Funds & Monitor Rollout",
                }
            )

        state_users = [u for u in users if u.role == ROLE_STATE and u.state_code]
        by_iso: dict[str, User] = {}
        for u in state_users:
            iso = adapter.iso_for_state(str(u.state_code))
            preferred_uname = f"state_{iso.lower()}"
            if iso not in by_iso or u.username == preferred_uname:
                by_iso[iso] = u

        for iso, u in sorted(by_iso.items(), key=lambda kv: str(kv[1].state_name or kv[0])):
            sname = str(u.state_name or iso)
            accounts.append(
                {
                    "username": u.username,
                    "role": ROLE_STATE,
                    "state_code": iso,
                    "iso_code": iso,
                    "label": sname,
                    "hint": f"{sname} Nodal Officer ({iso})",
                }
            )
        return {"demo_mode": True, "accounts": accounts}

    @router.post("/auth/login")
    def ux_auth_login(payload: LoginRequest, response: Response) -> dict[str, Any]:
        with Session(engine) as session:
            user = authenticate_credentials(session, payload.username, payload.password)
            if user is None:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid username or password",
                )
            issue_session_cookie(response, user, cfg_ux)
            record_audit(
                session,
                entity_type="auth",
                entity_id=user.username,
                action="LOGIN",
                actor_username=user.username,
                actor_role=user.role,
                state_code=user.state_code,
            )
            session.commit()
            return {
                "authenticated": True,
                "user": {
                    "username": user.username,
                    "role": user.role,
                    "state_code": user.state_code,
                    "iso_code": (
                        state_iso_code(user.state_name or "", user.state_code or "")
                        if user.state_code
                        else None
                    ),
                    "state_name": user.state_name,
                    "display_name": user.display_name,
                    "designation": user.designation,
                },
            }

    @router.post("/auth/logout")
    def ux_auth_logout(response: Response) -> dict[str, bool]:
        clear_session_cookie(response, cfg_ux)
        return {"ok": True}

    # --- Proposals workflow (strictly protected; 403 for public or unauthorized scope) ---
    @router.get("/proposals")
    def list_proposals(request: Request) -> dict[str, Any]:
        principal = require_authenticated(request, cfg_ux, forbidden_on_anon=True)
        with Session(engine) as session:
            if principal.role == ROLE_CENTRAL:
                rows = session.exec(select(Proposal).order_by(desc(col(Proposal.updated_at)))).all()
            else:
                rows = session.exec(
                    select(Proposal)
                    .where(Proposal.state_code == (principal.state_code or ""))
                    .order_by(desc(col(Proposal.updated_at)))
                ).all()
            return {"proposals": [_proposal_to_dict(r) for r in rows]}

    @router.post("/proposals", status_code=status.HTTP_201_CREATED)
    def create_proposal(request: Request, payload: ProposalSaveRequest) -> dict[str, Any]:
        sc = adapter.canonical_state_code(payload.state_code)
        principal = require_state_officer(request, cfg_ux, sc)
        try:
            st_sum = adapter.get_summary(
                level="state", entity_id=sc, year=payload.target_year, scenario=payload.scenario
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        need_cr = float(st_sum["cost_to_close"]["total_inr_cr"])
        with Session(engine) as session:
            existing = session.exec(
                select(Proposal)
                .where(Proposal.state_code == sc)
                .order_by(desc(col(Proposal.version)))
            ).first()
            if existing and existing.status in {"DRAFT", "RETURNED"}:
                existing.scope_mode = payload.scope_mode
                existing.selected_districts_json = json.dumps(payload.selected_districts)
                existing.ask_inr_cr = round(float(payload.ask_inr_cr), 2)
                existing.model_need_inr_cr = round(need_cr, 2)
                existing.narrative_summary = payload.narrative_summary
                existing.narrative_assumptions = payload.narrative_assumptions
                existing.target_year = int(payload.target_year)
                existing.scenario = payload.scenario
                existing.updated_at = utc_now_iso()
                session.add(existing)
                record_audit(
                    session,
                    entity_type="proposal",
                    entity_id=str(existing.id),
                    action="UPDATE_DRAFT",
                    actor_username=principal.username,
                    actor_role=principal.role,
                    state_code=sc,
                    details={"ask_inr_cr": existing.ask_inr_cr},
                )
                session.commit()
                session.refresh(existing)
                return {"proposal": _proposal_to_dict(existing)}

            next_ver = (existing.version + 1) if existing else 1
            prop = Proposal(
                state_code=sc,
                state_name=str(st_sum["name"]),
                financial_year=cfg_ux.financial_year,
                status="DRAFT",
                scope_mode=payload.scope_mode,
                selected_districts_json=json.dumps(payload.selected_districts),
                ask_inr_cr=round(float(payload.ask_inr_cr), 2),
                model_need_inr_cr=round(need_cr, 2),
                narrative_summary=payload.narrative_summary,
                narrative_assumptions=payload.narrative_assumptions,
                target_year=int(payload.target_year),
                scenario=payload.scenario,
                version=next_ver,
                created_by=principal.username,
            )
            session.add(prop)
            session.flush()
            record_audit(
                session,
                entity_type="proposal",
                entity_id=str(prop.id),
                action="CREATE_DRAFT",
                actor_username=principal.username,
                actor_role=principal.role,
                state_code=sc,
                details={"ask_inr_cr": prop.ask_inr_cr},
            )
            session.commit()
            session.refresh(prop)
            return {"proposal": _proposal_to_dict(prop)}

    @router.put("/proposals/{proposal_id}")
    def update_proposal(
        proposal_id: int,
        request: Request,
        payload: ProposalSaveRequest,
    ) -> dict[str, Any]:
        with Session(engine) as session:
            prop = session.get(Proposal, proposal_id)
            if prop is None:
                raise HTTPException(status_code=404, detail="Proposal not found")
            principal = require_state_officer(request, cfg_ux, prop.state_code)
            if prop.status not in {"DRAFT", "RETURNED"}:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Cannot edit proposal in status {prop.status}",
                )
            prop.scope_mode = payload.scope_mode
            prop.selected_districts_json = json.dumps(payload.selected_districts)
            prop.ask_inr_cr = round(float(payload.ask_inr_cr), 2)
            prop.narrative_summary = payload.narrative_summary
            prop.narrative_assumptions = payload.narrative_assumptions
            prop.target_year = int(payload.target_year)
            prop.scenario = payload.scenario
            prop.updated_at = utc_now_iso()
            session.add(prop)
            record_audit(
                session,
                entity_type="proposal",
                entity_id=str(prop.id),
                action="EDIT_DRAFT",
                actor_username=principal.username,
                actor_role=principal.role,
                state_code=prop.state_code,
            )
            session.commit()
            session.refresh(prop)
            return {"proposal": _proposal_to_dict(prop)}

    @router.post("/proposals/{proposal_id}/submit")
    def submit_proposal(proposal_id: int, request: Request) -> dict[str, Any]:
        with Session(engine) as session:
            prop = session.get(Proposal, proposal_id)
            if prop is None:
                raise HTTPException(status_code=404, detail="Proposal not found")
            principal = require_state_officer(request, cfg_ux, prop.state_code)
            if prop.status not in {"DRAFT", "RETURNED"}:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Proposal in status '{prop.status}' cannot be submitted",
                )
            was_returned = prop.status == "RETURNED"
            if not prop.reference_no:
                iso = adapter.iso_for_state(prop.state_code)
                prop.reference_no = f"{iso}/EVI/{prop.financial_year}/{prop.id:04d}"
            prop.status = "SUBMITTED"
            prop.submitted_at = utc_now_iso()
            prop.updated_at = prop.submitted_at
            if was_returned:
                prop.version += 1

            snapshot = _build_proposal_document(adapter, prop)
            doc_hash = compute_doc_hash(snapshot)
            session.add(
                ProposalVersion(
                    proposal_id=int(prop.id or 0),
                    version=prop.version,
                    snapshot_json=json.dumps(snapshot),
                    doc_hash=doc_hash,
                    created_by=principal.username,
                )
            )
            session.add(prop)
            session.add(
                Notification(
                    recipient_role=ROLE_CENTRAL,
                    recipient_state=None,
                    title=f"Proposal Submitted: {prop.state_name}",
                    message=f"{prop.reference_no} submitted requesting ₹{prop.ask_inr_cr:.2f} Cr",
                    entity_type="proposal",
                    entity_id=str(prop.id),
                )
            )
            record_audit(
                session,
                entity_type="proposal",
                entity_id=str(prop.id),
                action="SUBMIT",
                actor_username=principal.username,
                actor_role=principal.role,
                state_code=prop.state_code,
                details={"reference_no": prop.reference_no, "doc_hash": doc_hash},
            )
            session.commit()
            session.refresh(prop)
            return {"proposal": _proposal_to_dict(prop), "doc_hash": doc_hash}

    @router.post("/proposals/{proposal_id}/withdraw")
    def withdraw_proposal(proposal_id: int, request: Request) -> dict[str, Any]:
        with Session(engine) as session:
            prop = session.get(Proposal, proposal_id)
            if prop is None:
                raise HTTPException(status_code=404, detail="Proposal not found")
            principal = require_state_officer(request, cfg_ux, prop.state_code)
            if prop.status != "SUBMITTED":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Only unreviewed SUBMITTED proposals can be withdrawn",
                )
            prop.status = "DRAFT"
            prop.updated_at = utc_now_iso()
            session.add(prop)
            record_audit(
                session,
                entity_type="proposal",
                entity_id=str(prop.id),
                action="WITHDRAW",
                actor_username=principal.username,
                actor_role=principal.role,
                state_code=prop.state_code,
            )
            session.commit()
            session.refresh(prop)
            return {"proposal": _proposal_to_dict(prop)}

    @router.post("/proposals/{proposal_id}/return")
    def return_proposal(
        proposal_id: int,
        request: Request,
        payload: ProposalReviewRequest,
    ) -> dict[str, Any]:
        principal = require_central_officer(request, cfg_ux)
        with Session(engine) as session:
            prop = session.get(Proposal, proposal_id)
            if prop is None:
                raise HTTPException(status_code=404, detail="Proposal not found")
            prop.status = "RETURNED"
            prop.review_comment = payload.comment or "Returned for district scope revision."
            prop.updated_at = utc_now_iso()
            session.add(prop)
            session.add(
                Notification(
                    recipient_role=ROLE_STATE,
                    recipient_state=prop.state_code,
                    title="Proposal Returned for Revision",
                    message=prop.review_comment,
                    entity_type="proposal",
                    entity_id=str(prop.id),
                )
            )
            record_audit(
                session,
                entity_type="proposal",
                entity_id=str(prop.id),
                action="RETURN_WITH_COMMENT",
                actor_username=principal.username,
                actor_role=principal.role,
                state_code=prop.state_code,
                details={"comment": prop.review_comment},
            )
            session.commit()
            session.refresh(prop)
            return {"proposal": _proposal_to_dict(prop)}

    @router.post("/proposals/{proposal_id}/accept")
    def accept_proposal(
        proposal_id: int,
        request: Request,
        payload: ProposalReviewRequest,
    ) -> dict[str, Any]:
        principal = require_central_officer(request, cfg_ux)
        with Session(engine) as session:
            prop = session.get(Proposal, proposal_id)
            if prop is None:
                raise HTTPException(status_code=404, detail="Proposal not found")
            prop.review_comment = payload.comment or "Accepted into national allocation pool."
            prop.updated_at = utc_now_iso()
            session.add(prop)
            record_audit(
                session,
                entity_type="proposal",
                entity_id=str(prop.id),
                action="ACCEPT_REVIEW",
                actor_username=principal.username,
                actor_role=principal.role,
                state_code=prop.state_code,
                details={"comment": prop.review_comment},
            )
            session.commit()
            session.refresh(prop)
            return {"proposal": _proposal_to_dict(prop)}

    @router.get("/proposals/{proposal_id}/document")
    def get_proposal_document(proposal_id: int, request: Request) -> dict[str, Any]:
        principal = require_authenticated(request, cfg_ux, forbidden_on_anon=True)
        with Session(engine) as session:
            prop = session.get(Proposal, proposal_id)
            if prop is None:
                raise HTTPException(status_code=404, detail="Proposal not found")
            if principal.role != ROLE_CENTRAL and prop.state_code != (principal.state_code or ""):
                raise HTTPException(
                    status_code=403, detail="Access denied to other state's document"
                )
            ver = session.exec(
                select(ProposalVersion)
                .where(ProposalVersion.proposal_id == proposal_id)
                .order_by(desc(col(ProposalVersion.version)))
            ).first()
            doc = _build_proposal_document(adapter, prop)
            doc_hash = ver.doc_hash if ver else compute_doc_hash(doc)
            return {"document": doc, "doc_hash": doc_hash}

    # --- Central Allocation routes (strictly Central Officer only; 403 otherwise) ---
    @router.post("/allocations/preview")
    def preview_allocation(
        request: Request,
        payload: AllocationPreviewRequest,
    ) -> dict[str, Any]:
        require_central_officer(request, cfg_ux)
        asks: dict[str, float] = {}
        with Session(engine) as session:
            props = session.exec(
                select(Proposal).where(
                    col(Proposal.status).in_(["SUBMITTED", "ALLOCATED", "PLAN_CONFIRMED"])
                )
            ).all()
            eligible_states = {p.state_code for p in props}
            if payload.respect_proposal_caps:
                for p in props:
                    asks[p.state_code] = max(asks.get(p.state_code, 0.0), float(p.ask_inr_cr))
        return adapter.preview_central_allocation(
            budget_inr_cr=payload.budget_inr_cr,
            alpha=payload.alpha,
            target_year=payload.target_year,
            scenario=payload.scenario,
            proposal_asks_cr=asks if asks else None,
            state_overrides_cr=payload.state_overrides_cr,
            eligible_state_codes=eligible_states,
        )

    @router.post("/allocations")
    def confirm_allocation(
        request: Request,
        payload: AllocationPreviewRequest,
    ) -> dict[str, Any]:
        principal = require_central_officer(request, cfg_ux)
        asks: dict[str, float] = {}
        with Session(engine) as session:
            props = session.exec(
                select(Proposal).where(
                    col(Proposal.status).in_(["SUBMITTED", "ALLOCATED", "PLAN_CONFIRMED"])
                )
            ).all()
            eligible_states = {p.state_code for p in props}
            if payload.respect_proposal_caps:
                for p in props:
                    asks[p.state_code] = max(asks.get(p.state_code, 0.0), float(p.ask_inr_cr))

            res = adapter.preview_central_allocation(
                budget_inr_cr=payload.budget_inr_cr,
                alpha=payload.alpha,
                target_year=payload.target_year,
                scenario=payload.scenario,
                proposal_asks_cr=asks if asks else None,
                state_overrides_cr=payload.state_overrides_cr,
                eligible_state_codes=eligible_states,
            )
            batch = AllocationBatch(
                name=payload.name,
                total_budget_inr_cr=res["total_budget_inr_cr"],
                alpha=res["alpha"],
                target_year=res["target_year"],
                scenario=res["scenario"],
                allocations_json=json.dumps(res["state_allocations"]),
                metrics_json=json.dumps(
                    {
                        "allocated_total_inr_cr": res["allocated_total_inr_cr"],
                        "funded_states": res["funded_states"],
                        "total_added_kwh_day": res["total_added_kwh_day"],
                        "gini_service_ratio": res["gini_service_ratio"],
                        "atkinson_service_ratio": res["atkinson_service_ratio"],
                    }
                ),
                invariants_json=json.dumps(res["invariants"]),
                confirmed=True,
                created_by=principal.username,
            )
            session.add(batch)
            session.flush()

            by_state = {r["state_code"]: r for r in res["state_allocations"]}
            for p in props:
                alloc_row = by_state.get(p.state_code)
                if alloc_row and alloc_row["allocated_inr_cr"] > 0:
                    p.allocated_inr_cr = float(alloc_row["allocated_inr_cr"])
                    if p.status == "SUBMITTED":
                        p.status = "ALLOCATED"
                    p.updated_at = utc_now_iso()
                    session.add(p)

            # Update StatePlan funding envelope across all allocated states
            for sc, r in by_state.items():
                alloc_val = float(r["allocated_inr_cr"])
                if alloc_val <= 0:
                    continue
                sp = session.exec(select(StatePlan).where(StatePlan.state_code == sc)).first()
                ask_val = asks.get(sc, alloc_val)
                if sp is None:
                    sp = StatePlan(
                        state_code=sc,
                        allocation_batch_id=batch.id,
                        allocated_inr_cr=alloc_val,
                        asked_inr_cr=ask_val,
                    )
                else:
                    sp.allocation_batch_id = batch.id
                    sp.allocated_inr_cr = alloc_val
                    sp.asked_inr_cr = ask_val
                session.add(sp)
                session.add(
                    Notification(
                        recipient_role=ROLE_STATE,
                        recipient_state=sc,
                        title=f"Central Allocation Confirmed: ₹{alloc_val:.2f} Cr",
                        message=f"MHI allocated ₹{alloc_val:.2f} Cr for FY {cfg_ux.financial_year}. Proceed to District/Site planning.",
                        entity_type="allocation",
                        entity_id=str(batch.id),
                    )
                )

            record_audit(
                session,
                entity_type="allocation",
                entity_id=str(batch.id),
                action="CONFIRM_ALLOCATION",
                actor_username=principal.username,
                actor_role=principal.role,
                details={
                    "budget_inr_cr": res["total_budget_inr_cr"],
                    "funded_states": res["funded_states"],
                    "custom_overrides": payload.state_overrides_cr or {},
                },
            )
            session.commit()
            session.refresh(batch)
            try:
                from evplan.recsys.ux_hooks import dispatch_v2_runs_for_allocations

                dispatch_v2_runs_for_allocations(
                    ux_engine=engine,
                    state_allocations=res["state_allocations"],
                    horizon_year=int(payload.target_year),
                    scenario=str(payload.scenario),
                )
            except Exception:
                pass
            return {"allocation_id": batch.id, **res}

    @router.get("/allocations/latest")
    def latest_allocation(request: Request) -> dict[str, Any]:
        require_central_officer(request, cfg_ux)
        with Session(engine) as session:
            batch = session.exec(
                select(AllocationBatch)
                .where(AllocationBatch.confirmed)
                .order_by(desc(col(AllocationBatch.id)))
            ).first()
            if batch is None:
                return {"exists": False, "allocation": None}
            metrics = json.loads(batch.metrics_json) if batch.metrics_json else {}
            return {
                "exists": True,
                "allocation": {
                    "id": batch.id,
                    "allocation_id": batch.id,
                    "name": batch.name,
                    "total_budget_inr_cr": batch.total_budget_inr_cr,
                    "alpha": batch.alpha,
                    "target_year": batch.target_year,
                    "scenario": batch.scenario,
                    "allocated_total_inr_cr": float(metrics.get("allocated_total_inr_cr", 0.0)),
                    "funded_states": int(metrics.get("funded_states", 0)),
                    "total_added_kwh_day": float(metrics.get("total_added_kwh_day", 0.0)),
                    "gini_service_ratio": float(metrics.get("gini_service_ratio", 0.0)),
                    "atkinson_service_ratio": float(metrics.get("atkinson_service_ratio", 0.0)),
                    "state_allocations": json.loads(batch.allocations_json),
                    "metrics": metrics,
                    "invariants": json.loads(batch.invariants_json),
                    "created_at": batch.created_at,
                },
            }

    # --- State Plan & Site Execution Workspace (strictly State Officer of state_code) ---
    @router.get("/state-plans/{state_code}")
    def get_state_plan(
        state_code: str,
        request: Request,
        year: int = Query(default=2026),
        scenario: str = Query(default="base"),
    ) -> dict[str, Any]:
        sc = adapter.canonical_state_code(state_code)
        principal = require_authenticated(request, cfg_ux, forbidden_on_anon=True)
        if principal.role == ROLE_STATE and (principal.state_code or "").upper() != sc:
            raise HTTPException(
                status_code=403,
                detail=f"State officer cannot open workspace for '{sc}'",
            )
        with Session(engine) as session:
            prop = session.exec(
                select(Proposal)
                .where(Proposal.state_code == sc)
                .order_by(desc(col(Proposal.version)))
            ).first()
            sp = session.exec(select(StatePlan).where(StatePlan.state_code == sc)).first()
            allocated_cr = (
                float(sp.allocated_inr_cr)
                if sp
                else (float(prop.allocated_inr_cr) if prop else 0.0)
            )
            asked_cr = float(sp.asked_inr_cr) if sp else (float(prop.ask_inr_cr) if prop else 0.0)
            overrides = session.exec(
                select(SiteOverride)
                .where(SiteOverride.state_code == sc)
                .order_by(col(SiteOverride.id))
            ).all()
            ov_map = {o.original_site_id: o for o in overrides}

        options = adapter.state_ranked_plan_options(
            state_code=sc,
            allocated_inr_cr=allocated_cr,
            target_year=year,
            scenario=scenario,
        )
        for s in options.get("ranked_sites", []):
            ov = ov_map.get(s["site_id"])
            if ov is not None:
                s["orig_lat"] = s["lat"]
                s["orig_lon"] = s["lon"]
                s["lat"] = float(ov.new_lat)
                s["lon"] = float(ov.new_lon)
                s["is_relocated"] = True
                s["relocate_reason"] = ov.reason_category
                s["relocate_note"] = ov.reason_note
                s["delta_served_kwh"] = float(ov.delta_served_kwh)
                s["marginal_sigma_kwh"] = max(
                    10.0, round(float(s["marginal_sigma_kwh"]) + float(ov.delta_served_kwh), 1)
                )
        return {
            "state_code": sc,
            "proposal": _proposal_to_dict(prop) if prop else None,
            "allocated_inr_cr": allocated_cr,
            "asked_inr_cr": asked_cr,
            "plan_confirmed": bool(sp.confirmed) if sp else False,
            "selected_districts": json.loads(sp.selected_districts_json) if sp else [],
            "selected_site_ids": json.loads(sp.selected_sites_json) if sp else [],
            "options": options,
        }

    @router.post("/state-plans/{state_code}/confirm")
    def confirm_state_plan(
        state_code: str,
        request: Request,
        payload: StatePlanConfirmRequest,
    ) -> dict[str, Any]:
        sc = adapter.canonical_state_code(state_code)
        principal = require_state_officer(request, cfg_ux, sc)
        with Session(engine) as session:
            prop = session.exec(
                select(Proposal)
                .where(Proposal.state_code == sc)
                .order_by(desc(col(Proposal.version)))
            ).first()
            sp = session.exec(select(StatePlan).where(StatePlan.state_code == sc)).first()
            allocated_cr = (
                float(sp.allocated_inr_cr)
                if sp
                else (float(prop.allocated_inr_cr) if prop else 0.0)
            )
            if sp is None:
                sp = StatePlan(
                    state_code=sc,
                    allocated_inr_cr=allocated_cr,
                    asked_inr_cr=float(prop.ask_inr_cr) if prop else allocated_cr,
                )

            options = adapter.state_ranked_plan_options(
                state_code=sc,
                allocated_inr_cr=allocated_cr if allocated_cr > 0 else 25.0,
                target_year=payload.target_year,
                scenario=payload.scenario,
            )
            chosen_ids = set(payload.selected_site_ids)
            if not chosen_ids:
                chosen_dists = set(payload.selected_districts)
                for s in options["ranked_sites"]:
                    if (
                        not chosen_dists
                        or s["district_name"] in chosen_dists
                        or s["city_id"] in chosen_dists
                    ) and s["is_open"]:
                        chosen_ids.add(s["site_id"])

            if allocated_cr > 0:
                chosen_spend_inr = sum(
                    float(s["spend_inr"])
                    for s in options["ranked_sites"]
                    if s["site_id"] in chosen_ids
                )
                if chosen_spend_inr > allocated_cr * 1e7 + 100000.0:
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"Selected sites cost (₹{chosen_spend_inr / 1e7:.2f} Cr) exceeds "
                            f"Central allocation (₹{allocated_cr:.2f} Cr)."
                        ),
                    )

            sp.selected_districts_json = json.dumps(payload.selected_districts)
            sp.selected_sites_json = json.dumps(sorted(chosen_ids))
            sp.confirmed = True
            sp.confirmed_by = principal.username
            sp.confirmed_at = utc_now_iso()
            session.add(sp)

            overrides = session.exec(
                select(SiteOverride)
                .where(SiteOverride.state_code == sc)
                .order_by(col(SiteOverride.id))
            ).all()
            ov_map = {o.original_site_id: o for o in overrides}

            # Sync SiteTracking entries cleanly (remove deselected 'Planned' rows, add new selections)
            existing_track = {
                t.site_id: t
                for t in session.exec(
                    select(SiteTracking).where(SiteTracking.state_code == sc)
                ).all()
            }
            for sid, t in existing_track.items():
                if sid not in chosen_ids and t.status == "Planned":
                    session.delete(t)

            for s in options["ranked_sites"]:
                if s["site_id"] in chosen_ids and s["site_id"] not in existing_track:
                    ov = ov_map.get(s["site_id"])
                    lat_val = float(ov.new_lat) if ov else float(s["lat"])
                    lon_val = float(ov.new_lon) if ov else float(s["lon"])
                    kwh_val = (
                        max(10.0, float(s["marginal_sigma_kwh"]) + float(ov.delta_served_kwh))
                        if ov
                        else float(s["marginal_sigma_kwh"])
                    )
                    session.add(
                        SiteTracking(
                            site_id=s["site_id"],
                            state_code=sc,
                            city_id=s["city_id"],
                            district_name=s["district_name"],
                            site_name=s["site_name"],
                            lat=lat_val,
                            lon=lon_val,
                            charger_mix_json=json.dumps(s["charger_mix"]),
                            cost_inr=float(s["spend_inr"]),
                            marginal_kwh=kwh_val,
                            status="Planned",
                            updated_by=principal.username,
                        )
                    )

            if prop and prop.status in {"ALLOCATED", "SUBMITTED"}:
                prop.status = "PLAN_CONFIRMED"
                prop.updated_at = utc_now_iso()
                session.add(prop)

            record_audit(
                session,
                entity_type="state_plan",
                entity_id=sc,
                action="CONFIRM_PLAN",
                actor_username=principal.username,
                actor_role=principal.role,
                state_code=sc,
                details={"site_count": len(chosen_ids)},
            )
            session.commit()
            return {"ok": True, "confirmed_sites": len(chosen_ids)}

    @router.get("/sites/{state_code}")
    def list_state_sites(state_code: str, request: Request) -> dict[str, Any]:
        sc = adapter.canonical_state_code(state_code)
        principal = require_authenticated(request, cfg_ux, forbidden_on_anon=True)
        if principal.role == ROLE_STATE and (principal.state_code or "").upper() != sc:
            raise HTTPException(status_code=403, detail="Access denied to other state's sites")
        with Session(engine) as session:
            tracks = session.exec(select(SiteTracking).where(SiteTracking.state_code == sc)).all()
            overrides = session.exec(
                select(SiteOverride).where(SiteOverride.state_code == sc)
            ).all()
            ov_map = {o.original_site_id: o for o in overrides}
            return {
                "sites": [
                    {
                        "site_id": t.site_id,
                        "state_code": t.state_code,
                        "city_id": t.city_id,
                        "district_name": t.district_name,
                        "site_name": t.site_name,
                        "lat": t.lat,
                        "lon": t.lon,
                        "charger_mix": json.loads(t.charger_mix_json or "{}"),
                        "cost_inr": t.cost_inr,
                        "marginal_kwh": t.marginal_kwh,
                        "status": t.status,
                        "notes": t.notes,
                        "updated_at": t.updated_at,
                        "override": (
                            {
                                "reason_category": ov_map[t.site_id].reason_category,
                                "reason_note": ov_map[t.site_id].reason_note,
                                "new_lat": ov_map[t.site_id].new_lat,
                                "new_lon": ov_map[t.site_id].new_lon,
                                "within_district": ov_map[t.site_id].within_district,
                                "snap_to_road_m": ov_map[t.site_id].snap_to_road_m,
                                "min_spacing_m": ov_map[t.site_id].min_spacing_m,
                                "delta_served_kwh": ov_map[t.site_id].delta_served_kwh,
                                "delta_coverage_pct": ov_map[t.site_id].delta_coverage_pct,
                            }
                            if t.site_id in ov_map
                            else None
                        ),
                    }
                    for t in tracks
                ]
            }

    @router.patch("/sites/{site_id:path}/status")
    def update_site_status(
        site_id: str,
        request: Request,
        payload: SiteStatusUpdateRequest,
    ) -> dict[str, Any]:
        if payload.status not in SITE_STATUSES:
            raise HTTPException(status_code=400, detail=f"Invalid site status '{payload.status}'")
        with Session(engine) as session:
            track = session.exec(
                select(SiteTracking).where(SiteTracking.site_id == site_id)
            ).first()
            if track is None:
                raise HTTPException(status_code=404, detail="Tracked site not found")
            principal = require_state_officer(request, cfg_ux, track.state_code)
            track.status = payload.status
            track.notes = payload.notes
            track.updated_by = principal.username
            track.updated_at = utc_now_iso()
            session.add(track)

            # Advance state proposal status into IN_EXECUTION / COMPLETED cleanly
            all_st = session.exec(
                select(SiteTracking).where(SiteTracking.state_code == track.state_code)
            ).all()
            prop = session.exec(
                select(Proposal)
                .where(Proposal.state_code == track.state_code)
                .order_by(desc(col(Proposal.version)))
            ).first()
            if prop:
                if all_st and all(s.status in {"Completed", "Cannot build"} for s in all_st):
                    prop.status = "COMPLETED"
                elif prop.status in {"PLAN_CONFIRMED", "ALLOCATED"}:
                    prop.status = "IN_EXECUTION"
                session.add(prop)

            record_audit(
                session,
                entity_type="site",
                entity_id=site_id,
                action="STATUS_CHANGE",
                actor_username=principal.username,
                actor_role=principal.role,
                state_code=track.state_code,
                details={"status": payload.status},
            )
            session.commit()
            if track.status == "Completed":
                try:
                    from evplan.recsys.ux_hooks import sync_completed_ux_site_to_core_stations

                    sync_completed_ux_site_to_core_stations(
                        state_code=track.state_code,
                        site_name=track.site_name,
                        lat=float(track.lat),
                        lon=float(track.lon),
                    )
                    adapter.invalidate_v2_caches(track.state_code)
                except Exception:
                    pass
            return {"ok": True, "status": track.status}

    @router.post("/overrides/check")
    def check_override_pin(request: Request, payload: OverrideCheckRequest) -> dict[str, Any]:
        sc = adapter.canonical_state_code(payload.state_code)
        require_state_officer(request, cfg_ux, sc)
        return adapter.check_site_override(
            state_code=sc,
            city_id=payload.city_id,
            district_name=payload.district_name,
            original_site_id=payload.original_site_id,
            new_lat=payload.new_lat,
            new_lon=payload.new_lon,
            orig_lat=payload.orig_lat,
            orig_lon=payload.orig_lon,
            orig_marginal_kwh=payload.orig_marginal_kwh,
        )

    @router.post("/sites/{site_id:path}/override")
    def submit_site_override(
        site_id: str,
        request: Request,
        payload: OverrideSubmitRequest,
    ) -> dict[str, Any]:
        if payload.reason_category not in OVERRIDE_REASONS:
            raise HTTPException(status_code=400, detail="Invalid override reason category")
        sc = adapter.canonical_state_code(payload.state_code)
        principal = require_state_officer(request, cfg_ux, sc)
        check = adapter.check_site_override(
            state_code=sc,
            city_id=payload.city_id,
            district_name=payload.district_name,
            original_site_id=site_id,
            new_lat=payload.new_lat,
            new_lon=payload.new_lon,
            orig_lat=payload.orig_lat,
            orig_lon=payload.orig_lon,
            orig_marginal_kwh=payload.orig_marginal_kwh,
        )
        with Session(engine) as session:
            track = session.exec(
                select(SiteTracking).where(SiteTracking.site_id == site_id)
            ).first()
            if track is not None:
                track.lat = float(check["new_lat"])
                track.lon = float(check["new_lon"])
                track.marginal_kwh = float(check["estimated_served_kwh"])
                if payload.mode == "cannot_build":
                    track.status = "Cannot build"
                track.notes = f"[{payload.reason_category}] {payload.reason_note}"
                track.updated_by = principal.username
                track.updated_at = utc_now_iso()
                session.add(track)

            ov = SiteOverride(
                original_site_id=site_id,
                state_code=sc,
                city_id=payload.city_id,
                reason_category=payload.reason_category,
                reason_note=payload.reason_note,
                new_lat=check["new_lat"],
                new_lon=check["new_lon"],
                within_district=bool(check["within_district"]),
                snap_to_road_m=float(check["snap_to_road_m"]),
                min_spacing_m=float(check["min_spacing_m"]),
                delta_served_kwh=float(check["delta_served_kwh"]),
                delta_coverage_pct=float(check["delta_coverage_pct"]),
                created_by=principal.username,
                flagged_central=True,
            )
            session.add(ov)
            action_label = "RELOCATE_SITE_PIN" if payload.mode == "relocate" else "CANNOT_BUILD_REPLACEMENT"
            title_prefix = "Site Location Adjusted" if payload.mode == "relocate" else "Site Replacement Flagged"
            session.add(
                Notification(
                    recipient_role=ROLE_CENTRAL,
                    recipient_state=None,
                    title=f"{title_prefix} ({payload.state_code.upper()})",
                    message=f"{site_id} moved ({payload.reason_category}); Δ {check['delta_served_kwh']} kWh/d",
                    entity_type="override",
                    entity_id=site_id,
                )
            )
            record_audit(
                session,
                entity_type="site_override",
                entity_id=site_id,
                action=action_label,
                actor_username=principal.username,
                actor_role=principal.role,
                state_code=payload.state_code.upper(),
                details={**check, "reason_category": payload.reason_category, "mode": payload.mode},
            )
            session.commit()
            return {"ok": True, "check": check, "flagged_central": True}

    @router.delete("/sites/{site_id:path}/override")
    def reset_site_override(site_id: str, request: Request) -> dict[str, Any]:
        principal = require_authenticated(request, cfg_ux, forbidden_on_anon=True)
        with Session(engine) as session:
            overrides = session.exec(
                select(SiteOverride).where(SiteOverride.original_site_id == site_id)
            ).all()
            if not overrides:
                return {"ok": True, "removed": 0}
            sc = overrides[0].state_code
            if principal.role != ROLE_CENTRAL and (principal.state_code or "").upper() != sc:
                raise HTTPException(status_code=403, detail="Access denied to other state's site")
            for ov in overrides:
                session.delete(ov)
            track = session.exec(
                select(SiteTracking).where(SiteTracking.site_id == site_id)
            ).first()
            if track is not None:
                cands = adapter._get_real_candidates_df()
                m = cands[cands["site_id"].astype(str) == site_id] if not cands.empty else cands
                if not m.empty:
                    track.lat = float(m.iloc[0]["lat"])
                    track.lon = float(m.iloc[0]["lon"])
                if track.status == "Cannot build":
                    track.status = "Planned"
                track.notes = ""
                track.updated_by = principal.username
                track.updated_at = utc_now_iso()
                session.add(track)
            session.commit()
            return {"ok": True, "removed": len(overrides)}

    @router.get("/monitor/progress")
    def monitor_progress(request: Request) -> dict[str, Any]:
        require_central_officer(request, cfg_ux)
        with Session(engine) as session:
            props = session.exec(
                select(Proposal).order_by(col(Proposal.state_code), col(Proposal.version))
            ).all()
            plans = session.exec(select(StatePlan)).all()
            tracks = session.exec(select(SiteTracking)).all()
            overrides = session.exec(
                select(SiteOverride).order_by(desc(col(SiteOverride.id)))
            ).all()
            counts = {s: 0 for s in SITE_STATUSES}
            committed_cr = 0.0
            completed_cr = 0.0
            by_state: dict[str, dict[str, Any]] = {}
            latest_prop_by_state = {p.state_code: p for p in props}
            plan_by_state = {sp.state_code: sp for sp in plans}

            for sc, p in latest_prop_by_state.items():
                sp = plan_by_state.get(sc)
                alloc_val = float(sp.allocated_inr_cr) if sp else float(p.allocated_inr_cr or 0.0)
                by_state[sc] = {
                    "state_code": sc,
                    "state_name": p.state_name,
                    "status": p.status,
                    "allocated_inr_cr": alloc_val,
                    "planned": 0,
                    "verified": 0,
                    "installing": 0,
                    "completed": 0,
                    "replaced": 0,
                    "completion_pct": 0.0,
                }
            for sc, sp in plan_by_state.items():
                if sc not in by_state and float(sp.allocated_inr_cr or 0.0) > 0:
                    by_state[sc] = {
                        "state_code": sc,
                        "state_name": sc,
                        "status": "PLAN_CONFIRMED" if sp.confirmed else "ALLOCATED",
                        "allocated_inr_cr": float(sp.allocated_inr_cr),
                        "planned": 0,
                        "verified": 0,
                        "installing": 0,
                        "completed": 0,
                        "replaced": 0,
                        "completion_pct": 0.0,
                    }
            committed_cr = sum(float(rec["allocated_inr_cr"] or 0.0) for rec in by_state.values())
            for t in tracks:
                counts[t.status] = counts.get(t.status, 0) + 1
                st_rec = by_state.setdefault(
                    t.state_code,
                    {
                        "state_code": t.state_code,
                        "state_name": t.state_code,
                        "status": "IN_EXECUTION",
                        "allocated_inr_cr": 0.0,
                        "planned": 0,
                        "verified": 0,
                        "installing": 0,
                        "completed": 0,
                        "replaced": 0,
                        "completion_pct": 0.0,
                    },
                )
                if t.status == "Planned":
                    st_rec["planned"] += 1
                elif t.status == "Site verified":
                    st_rec["verified"] += 1
                elif t.status == "Under installation":
                    st_rec["installing"] += 1
                elif t.status == "Completed":
                    st_rec["completed"] += 1
                    completed_cr += float(t.cost_inr or 0.0) / 1e7
                elif t.status == "Cannot build":
                    st_rec["replaced"] += 1
            for rec in by_state.values():
                tot = (
                    rec["planned"]
                    + rec["verified"]
                    + rec["installing"]
                    + rec["completed"]
                    + rec["replaced"]
                )
                rec["completion_pct"] = (
                    round((rec["completed"] / max(1, tot)) * 100.0, 1) if tot > 0 else 0.0
                )

            return {
                "site_counts": counts,
                "funds_committed_cr": round(committed_cr, 2),
                "funds_completed_cr": round(completed_cr, 2),
                "override_count": len(overrides),
                "recent_overrides": [
                    {
                        "original_site_id": o.original_site_id,
                        "state_code": o.state_code,
                        "reason_category": o.reason_category,
                        "reason_note": o.reason_note,
                        "delta_served_kwh": o.delta_served_kwh,
                        "within_district": o.within_district,
                        "created_at": o.created_at,
                    }
                    for o in overrides[:15]
                ],
                "states": list(by_state.values()),
            }

    @router.get("/audit")
    def get_audit_log(
        request: Request,
        entity: str | None = Query(default=None),
        limit: int = Query(default=60, ge=1, le=200),
    ) -> dict[str, Any]:
        principal = require_authenticated(request, cfg_ux, forbidden_on_anon=True)
        with Session(engine) as session:
            stmt = select(AuditLog).order_by(desc(col(AuditLog.id)))
            if principal.role != ROLE_CENTRAL:
                stmt = stmt.where(AuditLog.state_code == (principal.state_code or ""))
            if entity:
                stmt = stmt.where(AuditLog.entity_type == entity)
            rows = session.exec(stmt.limit(limit)).all()
            return {
                "entries": [
                    {
                        "id": r.id,
                        "entity_type": r.entity_type,
                        "entity_id": r.entity_id,
                        "action": r.action,
                        "actor_username": r.actor_username,
                        "actor_role": r.actor_role,
                        "state_code": r.state_code,
                        "details": json.loads(r.details_json or "{}"),
                        "created_at": r.created_at,
                    }
                    for r in rows
                ]
            }

    app.include_router(router)
    return app


def _build_proposal_document(adapter: UXAnalyticsAdapter, prop: Proposal) -> dict[str, Any]:
    """Assemble full structured A4 Proposal Document JSON matching `UX_PLAN.md §6`."""
    st_summary = adapter.get_summary(
        level="state", entity_id=prop.state_code, year=prop.target_year, scenario=prop.scenario
    )
    districts = adapter.list_districts_for_state(
        prop.state_code, year=prop.target_year, scenario=prop.scenario
    )
    selected_set = set(json.loads(prop.selected_districts_json or "[]"))
    if prop.scope_mode == "SELECTED_DISTRICTS" and selected_set:
        scoped_districts = [
            d
            for d in districts
            if d["district_code"] in selected_set or d["district_name"] in selected_set
        ]
    else:
        scoped_districts = districts

    # Prorate table summary cleanly to ask
    total_model = sum(float(d["cost_to_close_inr_cr"]) for d in scoped_districts) or 1.0
    scale = min(1.5, float(prop.ask_inr_cr) / total_model) if prop.ask_inr_cr > 0 else 1.0
    district_rows = [
        {
            "district_code": d["district_code"],
            "district_name": d["district_name"],
            "evs": d["evs"],
            "existing_chargers": d["existing_chargers"],
            "gap_pct": d["gap_pct"],
            "ac_units": int(math.ceil(d["needed_ac_units"] * scale)) if d["needed_ac_units"] > 0 else 0,
            "dc_units": int(math.ceil(d["needed_dc_units"] * scale)) if d["needed_dc_units"] > 0 else 0,
            "cost_inr_cr": round(float(d["cost_to_close_inr_cr"]) * scale, 2),
        }
        for d in scoped_districts
    ]
    return {
        "header": {
            "title": "PM E-DRIVE / State EV Charging Infrastructure Investment Proposal",
            "reference_no": prop.reference_no or f"{prop.state_code}/DRAFT/{prop.version}",
            "financial_year": prop.financial_year,
            "date": (prop.submitted_at or prop.updated_at)[:10],
            "state_code": prop.state_code,
            "state_name": prop.state_name,
            "status": prop.status,
            "version": prop.version,
        },
        "executive_summary": prop.narrative_summary
        or f"Investment request of ₹{prop.ask_inr_cr:.2f} Cr for EV public charging rollout in {prop.state_name}.",
        "state_profile": {
            "evs": st_summary["evs"],
            "existing_chargers": st_summary["existing_chargers"],
            "chargers_by_type": st_summary["chargers_by_type"],
            "effective_supply_kwh_day": st_summary["effective_supply_kwh_day"],
            "demand_kwh_day": st_summary["demand_kwh_day"],
            "gap_pct": st_summary["gap_pct"],
            "model_need_inr_cr": prop.model_need_inr_cr,
            "ask_inr_cr": prop.ask_inr_cr,
        },
        "method_note": {
            "formula": "g_eff = 0.55 * g_cap + 0.25 * g_cov + 0.20 * g_acc",
            "description": "Effective charging supply capacity (kWh/day) modeled against VAHAN EV registrations, VIIRS nightlights, WorldPop density, IHMCL FASTag corridors, and OSM power nodes.",
            "provenance_legend": ["OBS", "FCST", "MODEL", "ASSUM"],
        },
        "district_table": district_rows,
        "phasing": [
            {
                "phase": "Phase 1 (Q1-Q2)",
                "share_pct": 40,
                "amount_inr_cr": round(prop.ask_inr_cr * 0.40, 2),
            },
            {
                "phase": "Phase 2 (Q3-Q4)",
                "share_pct": 60,
                "amount_inr_cr": round(prop.ask_inr_cr * 0.60, 2),
            },
        ],
        "assumptions": prop.narrative_assumptions
        or "PM E-DRIVE feeder hookup norms & standard 30kW/60kW DC benchmarks.",
        "signatories": [
            {
                "role": "State Nodal Officer (EVCI)",
                "authority": f"Transport / Energy Dept., {prop.state_name}",
            },
            {
                "role": "Competent Reviewing Authority",
                "authority": "Ministry of Heavy Industries / ICAT",
            },
        ],
    }


app = create_ux_app()
