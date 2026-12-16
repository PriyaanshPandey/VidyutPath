"""Application service layer enforcing RBAC, RLS transactions, and app.audit_log writes."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.engine import Engine

from api.auth import (
    AuthUser,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from api.db import rls_transaction, write_audit_log
from api.planner_engine import build_proposal_payload, run_state_placement_v2
from api.schemas import (
    AllocationCreateRequest,
    AllocationOut,
    BudgetPoolCreateRequest,
    BudgetPoolOut,
    ChargerUnitOut,
    CreateUserRequest,
    DataQualityResponse,
    DprSiteExportOut,
    EVCategoryTotal,
    EVDistrictSummaryRow,
    EVSummaryResponse,
    MHIProposalsResponse,
    MHIStateProposalSummary,
    ProposalCreateRequest,
    ProposalGenerateRequest,
    ProposalOut,
    ProposalUpdateRequest,
    RecommendRunRequest,
    RecommendRunResponse,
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
from db.connection import get_engine
from pipeline.dedupe.chargers import deterministic_station_id, deterministic_unit_id
from pipeline.transform.chargers import canonicalise_operator

ALLOWED_SITE_TRANSITIONS: dict[str, str] = {
    "shortlisted": "approved",
    "approved": "under_construction",
    "under_construction": "completed",
}
NODAL_CANONICAL_OPERATOR = "URJA-X Nodal Officer"


def _row_to_proposal(r: Any) -> ProposalOut:
    raw_payload = r["payload"]
    payload_dict = (
        dict(raw_payload) if isinstance(raw_payload, dict) else json.loads(str(raw_payload))
    )
    return ProposalOut(
        proposal_id=str(r["proposal_id"]),
        state_id=str(r["state_id"]),
        state_name=str(r["state_name"]) if r.get("state_name") is not None else None,
        fiscal_year=str(r["fiscal_year"]),
        requested_amount=float(r["requested_amount"]),
        status=r["status"],
        payload=payload_dict,
        submitted_by=str(r["submitted_by"]) if r["submitted_by"] is not None else None,
        submitted_at=r["submitted_at"],
        updated_at=r.get("updated_at"),
    )


def _as_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    return dict(json.loads(str(raw)))


def _row_to_site(r: Any) -> SiteOut:
    return SiteOut(
        site_id=str(r["site_id"]),
        allocation_id=str(r["allocation_id"]),
        state_id=str(r["state_id"]),
        candidate_id=str(r["candidate_id"]) if r["candidate_id"] is not None else None,
        district_id=str(r["district_id"]) if r.get("district_id") is not None else None,
        site_name=str(r["site_name"]) if r.get("site_name") is not None else None,
        latitude=float(r["latitude"]),
        longitude=float(r["longitude"]),
        status=str(r["status"]),
        estimated_cost_inr=float(r["estimated_cost_inr"])
        if r.get("estimated_cost_inr") is not None
        else None,
        planned_config=_as_dict(r.get("planned_config")),
        reasoning_scores=_as_dict(r.get("reasoning_scores")),
        dpr_path=str(r["dpr_path"]) if r.get("dpr_path") is not None else None,
        completed_at=r["completed_at"],
        completed_by=str(r["completed_by"]) if r["completed_by"] is not None else None,
        station_id=str(r["station_id"]) if r["station_id"] is not None else None,
    )


def authenticate_user(
    email: str,
    password: str,
    *,
    engine: Engine | None = None,
) -> TokenResponse:
    """Authenticate email + bcrypt password and log login to app.audit_log."""
    norm_email = email.strip().lower()
    with rls_transaction(None, engine=engine) as conn:
        row = (
            conn.execute(
                text(
                    """
                SELECT user_id, email, password_hash, role, state_id, full_name, is_active
                FROM app.users
                WHERE lower(email) = :email;
                """
                ),
                {"email": norm_email},
            )
            .mappings()
            .fetchone()
        )
        if (
            row is None
            or not bool(row["is_active"])
            or not verify_password(password, str(row["password_hash"]))
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password",
            )
        user = AuthUser(
            user_id=str(row["user_id"]),
            email=str(row["email"]),
            role=row["role"],
            state_id=str(row["state_id"]) if row["state_id"] is not None else None,
            full_name=str(row["full_name"]) if row["full_name"] is not None else None,
        )
        write_audit_log(
            conn,
            user_id=user.user_id,
            action="login",
            entity="user",
            entity_id=user.user_id,
            details={"email": user.email, "role": user.role},
        )
    return TokenResponse(
        access_token=create_access_token(user),
        refresh_token=create_refresh_token(user),
        user=UserOut(
            user_id=user.user_id,
            email=user.email,
            role=user.role,
            state_id=user.state_id,
            full_name=user.full_name,
            is_active=True,
        ),
    )


def refresh_tokens(refresh_token: str, *, engine: Engine | None = None) -> TokenResponse:
    """Validate refresh JWT and issue fresh access + refresh tokens."""
    claims = decode_token(refresh_token, expected_type="refresh")
    uid = str(claims["sub"])
    with rls_transaction(None, engine=engine) as conn:
        row = (
            conn.execute(
                text(
                    """
                SELECT user_id, email, role, state_id, full_name, is_active
                FROM app.users
                WHERE user_id = CAST(:uid AS uuid);
                """
                ),
                {"uid": uid},
            )
            .mappings()
            .fetchone()
        )
        if row is None or not bool(row["is_active"]):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User inactive or deleted",
            )
        user = AuthUser(
            user_id=str(row["user_id"]),
            email=str(row["email"]),
            role=row["role"],
            state_id=str(row["state_id"]) if row["state_id"] is not None else None,
            full_name=str(row["full_name"]) if row["full_name"] is not None else None,
        )
        write_audit_log(
            conn,
            user_id=user.user_id,
            action="token_refresh",
            entity="user",
            entity_id=user.user_id,
            details={"email": user.email},
        )
    return TokenResponse(
        access_token=create_access_token(user),
        refresh_token=create_refresh_token(user),
        user=UserOut(
            user_id=user.user_id,
            email=user.email,
            role=user.role,
            state_id=user.state_id,
            full_name=user.full_name,
            is_active=True,
        ),
    )


def list_users(admin_user: AuthUser, *, engine: Engine | None = None) -> list[UserOut]:
    if admin_user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")
    with rls_transaction(admin_user, engine=engine) as conn:
        rows = (
            conn.execute(
                text(
                    "SELECT user_id, email, role, state_id, full_name, is_active "
                    "FROM app.users ORDER BY created_at, email;"
                )
            )
            .mappings()
            .fetchall()
        )
    return [
        UserOut(
            user_id=str(r["user_id"]),
            email=str(r["email"]),
            role=r["role"],
            state_id=str(r["state_id"]) if r["state_id"] is not None else None,
            full_name=str(r["full_name"]) if r["full_name"] is not None else None,
            is_active=bool(r["is_active"]),
        )
        for r in rows
    ]


def create_user(
    admin_user: AuthUser,
    req: CreateUserRequest,
    *,
    engine: Engine | None = None,
) -> UserOut:
    if admin_user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")
    if req.role == "state" and not req.state_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="state role requires state_id",
        )
    uid = str(uuid.uuid4())
    pw_hash = hash_password(req.password)
    norm_email = req.email.strip().lower()
    with rls_transaction(admin_user, engine=engine) as conn:
        existing = conn.execute(
            text("SELECT 1 FROM app.users WHERE lower(email) = :email;"),
            {"email": norm_email},
        ).fetchone()
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"User email '{norm_email}' already exists",
            )
        conn.execute(
            text(
                """
                INSERT INTO app.users (user_id, email, password_hash, role, state_id, full_name, is_active)
                VALUES (CAST(:uid AS uuid), :email, :pw_hash, :role, :state_id, :full_name, true);
                """
            ),
            {
                "uid": uid,
                "email": norm_email,
                "pw_hash": pw_hash,
                "role": req.role,
                "state_id": req.state_id if req.role == "state" else None,
                "full_name": req.full_name,
            },
        )
        write_audit_log(
            conn,
            user_id=admin_user.user_id,
            action="create_user",
            entity="user",
            entity_id=uid,
            details={"email": norm_email, "role": req.role, "state_id": req.state_id},
        )
    return UserOut(
        user_id=uid,
        email=norm_email,
        role=req.role,
        state_id=req.state_id if req.role == "state" else None,
        full_name=req.full_name,
        is_active=True,
    )


def update_user(
    admin_user: AuthUser,
    target_user_id: str,
    req: UpdateUserRequest,
    *,
    engine: Engine | None = None,
) -> UserOut:
    if admin_user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")
    with rls_transaction(admin_user, engine=engine) as conn:
        cur = (
            conn.execute(
                text(
                    "SELECT user_id, email, role, state_id, full_name, is_active "
                    "FROM app.users WHERE user_id = CAST(:uid AS uuid);"
                ),
                {"uid": target_user_id},
            )
            .mappings()
            .fetchone()
        )
        if cur is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
        new_role = req.role or str(cur["role"])
        new_state = req.state_id if req.state_id is not None else cur["state_id"]
        new_name = req.full_name if req.full_name is not None else cur["full_name"]
        new_active = req.is_active if req.is_active is not None else bool(cur["is_active"])
        pw_sql = ", password_hash = :pw_hash" if req.password else ""
        params: dict[str, Any] = {
            "uid": target_user_id,
            "role": new_role,
            "state_id": new_state,
            "full_name": new_name,
            "is_active": new_active,
        }
        if req.password:
            params["pw_hash"] = hash_password(req.password)
        conn.execute(
            text(
                f"""
                UPDATE app.users
                SET role = :role,
                    state_id = :state_id,
                    full_name = :full_name,
                    is_active = :is_active
                    {pw_sql}
                WHERE user_id = CAST(:uid AS uuid);
                """
            ),
            params,
        )
        write_audit_log(
            conn,
            user_id=admin_user.user_id,
            action="update_user",
            entity="user",
            entity_id=target_user_id,
            details={"role": new_role, "state_id": new_state, "is_active": new_active},
        )
    return UserOut(
        user_id=target_user_id,
        email=str(cur["email"]),
        role=new_role,  # type: ignore[arg-type]
        state_id=str(new_state) if new_state is not None else None,
        full_name=str(new_name) if new_name is not None else None,
        is_active=new_active,
    )


def list_stations_query(
    *,
    bbox: str | None = None,
    state: str | None = None,
    district: str | None = None,
    status_filter: str | None = "active",
    limit: int = 100,
    offset: int = 0,
    as_geojson: bool = False,
    engine: Engine | None = None,
) -> StationListResponse | dict[str, Any]:
    """Query `core.stations` with bbox, state, district, pagination, and optional GeoJSON."""
    eng = engine or get_engine()
    clauses: list[str] = []
    params: dict[str, Any] = {"limit": limit, "offset": offset}

    if status_filter:
        clauses.append("s.status = :status_filter")
        params["status_filter"] = status_filter

    if state:
        clauses.append(
            "(s.state_id = :state_q OR lower(COALESCE(st.code, '')) = lower(:state_q) "
            "OR lower(COALESCE(st.name, '')) = lower(:state_q))"
        )
        params["state_q"] = state.strip()

    if district:
        clauses.append("(s.district_id = :dist_q OR lower(COALESCE(d.name, '')) = lower(:dist_q))")
        params["dist_q"] = district.strip()

    if bbox:
        parts = [p.strip() for p in bbox.split(",")]
        if len(parts) != 4:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="bbox must be 'min_lon,min_lat,max_lon,max_lat'",
            )
        try:
            min_lon, min_lat, max_lon, max_lat = (float(x) for x in parts)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="bbox coordinates must be numeric",
            ) from exc
        clauses.append(
            "s.geom::geometry && ST_MakeEnvelope(:min_lon, :min_lat, :max_lon, :max_lat, 4326)"
        )
        params.update(
            {
                "min_lon": min_lon,
                "min_lat": min_lat,
                "max_lon": max_lon,
                "max_lat": max_lat,
            }
        )

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    base_from = f"""
        FROM core.stations s
        LEFT JOIN core.states st ON st.state_id = s.state_id
        LEFT JOIN core.districts d ON d.district_id = s.district_id
        LEFT JOIN core.operators op ON op.operator_id = s.operator_id
        {where_sql}
    """

    with eng.connect() as conn:
        total = int(conn.execute(text(f"SELECT COUNT(*) {base_from};"), params).scalar_one())
        rows = (
            conn.execute(
                text(
                    f"""
                SELECT
                    s.station_id,
                    s.name,
                    s.operator_id,
                    op.name_canonical AS operator_name,
                    op.ownership,
                    s.address_text,
                    s.city_village,
                    s.state_id,
                    st.name AS state_name,
                    st.code AS state_code,
                    s.district_id,
                    d.name AS district_name,
                    ST_Y(s.geom::geometry) AS latitude,
                    ST_X(s.geom::geometry) AS longitude,
                    s.source,
                    s.status,
                    s.missed_refreshes,
                    s.geocode_quality,
                    COALESCE(u.unit_count, 0)::INTEGER AS unit_count,
                    COALESCE(u.conn_total, 0)::INTEGER AS connector_count_total,
                    COALESCE(u.total_kw, 0.0)::DOUBLE PRECISION AS total_kw
                FROM core.stations s
                LEFT JOIN core.states st ON st.state_id = s.state_id
                LEFT JOIN core.districts d ON d.district_id = s.district_id
                LEFT JOIN core.operators op ON op.operator_id = s.operator_id
                LEFT JOIN LATERAL (
                    SELECT
                        COUNT(*)::INTEGER AS unit_count,
                        COALESCE(SUM(COALESCE(cu.connector_count, 1)), 0)::INTEGER AS conn_total,
                        COALESCE(SUM(COALESCE(cu.charger_rating_kw, 0.0)), 0.0)::DOUBLE PRECISION AS total_kw
                    FROM core.charger_units cu
                    WHERE cu.station_id = s.station_id
                ) u ON true
                {where_sql}
                ORDER BY s.station_id
                LIMIT :limit OFFSET :offset;
                """
                ),
                params,
            )
            .mappings()
            .fetchall()
        )

    stations = [
        StationOut(
            station_id=str(r["station_id"]),
            name=str(r["name"]),
            operator_id=str(r["operator_id"]) if r["operator_id"] else None,
            operator_name=str(r["operator_name"]) if r["operator_name"] else None,
            ownership=str(r["ownership"]) if r["ownership"] else None,
            address_text=str(r["address_text"]) if r["address_text"] else None,
            city_village=str(r["city_village"]) if r["city_village"] else None,
            state_id=str(r["state_id"]) if r["state_id"] else None,
            state_name=str(r["state_name"]) if r["state_name"] else None,
            state_code=str(r["state_code"]) if r["state_code"] else None,
            district_id=str(r["district_id"]) if r["district_id"] else None,
            district_name=str(r["district_name"]) if r["district_name"] else None,
            latitude=round(float(r["latitude"]), 6),
            longitude=round(float(r["longitude"]), 6),
            source=str(r["source"]),
            status=str(r["status"]),
            missed_refreshes=int(r["missed_refreshes"]),
            geocode_quality=str(r["geocode_quality"]) if r["geocode_quality"] else None,
            unit_count=int(r["unit_count"]),
            connector_count_total=int(r["connector_count_total"]),
            total_kw=float(r["total_kw"]),
        )
        for r in rows
    ]

    if as_geojson:
        return {
            "type": "FeatureCollection",
            "total": total,
            "limit": limit,
            "offset": offset,
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [s.longitude, s.latitude]},
                    "properties": s.model_dump(exclude={"units"}),
                }
                for s in stations
            ],
        }

    return StationListResponse(total=total, limit=limit, offset=offset, stations=stations)


def get_station_detail(station_id: str, *, engine: Engine | None = None) -> StationOut:
    eng = engine or get_engine()
    with eng.connect() as conn:
        row = (
            conn.execute(
                text(
                    """
                SELECT
                    s.station_id,
                    s.name,
                    s.operator_id,
                    op.name_canonical AS operator_name,
                    op.ownership,
                    s.address_text,
                    s.city_village,
                    s.state_id,
                    st.name AS state_name,
                    st.code AS state_code,
                    s.district_id,
                    d.name AS district_name,
                    ST_Y(s.geom::geometry) AS latitude,
                    ST_X(s.geom::geometry) AS longitude,
                    s.source,
                    s.status,
                    s.missed_refreshes,
                    s.geocode_quality
                FROM core.stations s
                LEFT JOIN core.states st ON st.state_id = s.state_id
                LEFT JOIN core.districts d ON d.district_id = s.district_id
                LEFT JOIN core.operators op ON op.operator_id = s.operator_id
                WHERE s.station_id = :sid;
                """
                ),
                {"sid": station_id},
            )
            .mappings()
            .fetchone()
        )
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Station not found")

        units_rows = (
            conn.execute(
                text(
                    """
                SELECT unit_id, connector_type, charger_rating_kw, connector_rating_kw, connector_count
                FROM core.charger_units
                WHERE station_id = :sid
                ORDER BY unit_id;
                """
                ),
                {"sid": station_id},
            )
            .mappings()
            .fetchall()
        )

    units = [
        ChargerUnitOut(
            unit_id=str(u["unit_id"]),
            connector_type=str(u["connector_type"]) if u["connector_type"] else None,
            charger_rating_kw=float(u["charger_rating_kw"])
            if u["charger_rating_kw"] is not None
            else None,
            connector_rating_kw=float(u["connector_rating_kw"])
            if u["connector_rating_kw"] is not None
            else None,
            connector_count=int(u["connector_count"] or 1),
        )
        for u in units_rows
    ]
    return StationOut(
        station_id=str(row["station_id"]),
        name=str(row["name"]),
        operator_id=str(row["operator_id"]) if row["operator_id"] else None,
        operator_name=str(row["operator_name"]) if row["operator_name"] else None,
        ownership=str(row["ownership"]) if row["ownership"] else None,
        address_text=str(row["address_text"]) if row["address_text"] else None,
        city_village=str(row["city_village"]) if row["city_village"] else None,
        state_id=str(row["state_id"]) if row["state_id"] else None,
        state_name=str(row["state_name"]) if row["state_name"] else None,
        state_code=str(row["state_code"]) if row["state_code"] else None,
        district_id=str(row["district_id"]) if row["district_id"] else None,
        district_name=str(row["district_name"]) if row["district_name"] else None,
        latitude=round(float(row["latitude"]), 6),
        longitude=round(float(row["longitude"]), 6),
        source=str(row["source"]),
        status=str(row["status"]),
        missed_refreshes=int(row["missed_refreshes"]),
        geocode_quality=str(row["geocode_quality"]) if row["geocode_quality"] else None,
        unit_count=len(units),
        connector_count_total=sum(u.connector_count for u in units),
        total_kw=sum(float(u.charger_rating_kw or 0.0) for u in units),
        units=units,
    )


def get_ev_summary(
    *,
    state: str | None = None,
    district: str | None = None,
    engine: Engine | None = None,
) -> EVSummaryResponse:
    """Query `core.mv_ev_per_charger_by_district` optionally filtered by state/district."""
    eng = engine or get_engine()
    clauses: list[str] = []
    params: dict[str, Any] = {}
    if state:
        clauses.append(
            "(m.state_id = :st_q OR lower(COALESCE(st.code, '')) = lower(:st_q) "
            "OR lower(m.state_name) = lower(:st_q))"
        )
        params["st_q"] = state.strip()
    if district:
        clauses.append("(m.district_id = :dist_q OR lower(m.district_name) = lower(:dist_q))")
        params["dist_q"] = district.strip()
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    with eng.connect() as conn:
        rows = (
            conn.execute(
                text(
                    f"""
                SELECT
                    m.state_id,
                    m.state_name,
                    m.district_id,
                    m.district_name,
                    m.is_unmapped,
                    m.category,
                    m.ev_count,
                    m.station_count,
                    m.total_kw,
                    m.evs_per_station
                FROM core.mv_ev_per_charger_by_district m
                LEFT JOIN core.states st ON st.state_id = m.state_id
                {where_sql}
                ORDER BY m.state_name, m.is_unmapped, m.district_name, m.category;
                """
                ),
                params,
            )
            .mappings()
            .fetchall()
        )

    out_rows = [
        EVDistrictSummaryRow(
            state_id=str(r["state_id"]),
            state_name=str(r["state_name"]),
            district_id=str(r["district_id"]) if r["district_id"] else None,
            district_name=str(r["district_name"]),
            is_unmapped=bool(r["is_unmapped"]),
            category=str(r["category"]),
            ev_count=int(r["ev_count"]),
            station_count=int(r["station_count"]),
            total_kw=float(r["total_kw"]),
            evs_per_station=float(r["evs_per_station"])
            if r["evs_per_station"] is not None
            else None,
        )
        for r in rows
    ]
    cat_totals: dict[str, int] = {}
    for row in out_rows:
        cat_totals[row.category] = cat_totals.get(row.category, 0) + row.ev_count

    return EVSummaryResponse(
        state_filter=state,
        district_filter=district,
        total_evs=sum(cat_totals.values()),
        by_category=[
            EVCategoryTotal(category=k, ev_count=v) for k, v in sorted(cat_totals.items())
        ],
        rows=out_rows,
    )


def create_proposal(
    user: AuthUser,
    req: ProposalCreateRequest,
    *,
    state_id_override: str | None = None,
    engine: Engine | None = None,
) -> ProposalOut:
    if user.role == "mhi":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="MHI users cannot create state proposals",
        )
    target_state = (
        state_id_override if (user.role == "admin" and state_id_override) else user.state_id
    )
    if not target_state:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User has no assigned state_id",
        )
    if user.role == "state" and state_id_override and state_id_override != user.state_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="State users can only create proposals for their own state",
        )

    payload_data = (
        build_proposal_payload(
            target_state,
            req.requested_amount,
            scenario=req.scenario,
            alpha=req.alpha,
            engine=engine,
        )
        if (req.auto_generate or (not req.payload and req.requested_amount > 0))
        else req.payload
    )

    pid = str(uuid.uuid4())
    with rls_transaction(user, engine=engine) as conn:
        conn.execute(
            text(
                """
                INSERT INTO app.proposals (
                    proposal_id, state_id, fiscal_year, requested_amount, status, payload
                )
                VALUES (
                    CAST(:pid AS uuid), :sid, :fy, :amt, 'draft', CAST(:payload AS jsonb)
                );
                """
            ),
            {
                "pid": pid,
                "sid": target_state,
                "fy": req.fiscal_year,
                "amt": req.requested_amount,
                "payload": json.dumps(payload_data),
            },
        )
        write_audit_log(
            conn,
            user_id=user.user_id,
            action="create_proposal",
            entity="proposal",
            entity_id=pid,
            details={
                "state_id": target_state,
                "fiscal_year": req.fiscal_year,
                "requested_amount": req.requested_amount,
                "auto_generated": bool(req.auto_generate or not req.payload),
            },
        )
        row = (
            conn.execute(
                text(
                    """
                SELECT p.*, st.name AS state_name
                FROM app.proposals p
                LEFT JOIN core.states st ON st.state_id = p.state_id
                WHERE p.proposal_id = CAST(:pid AS uuid);
                """
                ),
                {"pid": pid},
            )
            .mappings()
            .one()
        )
    return _row_to_proposal(row)


def generate_proposal(
    user: AuthUser,
    req: ProposalGenerateRequest,
    *,
    state_id_override: str | None = None,
    engine: Engine | None = None,
) -> ProposalOut:
    """Explicit data-backed proposal builder calling `evplan` against DB tables."""
    return create_proposal(
        user,
        ProposalCreateRequest(
            fiscal_year=req.fiscal_year,
            requested_amount=req.requested_amount,
            payload={},
            auto_generate=True,
            scenario=req.scenario,
            alpha=req.alpha,
        ),
        state_id_override=state_id_override,
        engine=engine,
    )


def list_proposals(user: AuthUser, *, engine: Engine | None = None) -> list[ProposalOut]:
    """List proposals visible to the user under PostgreSQL RLS."""
    with rls_transaction(user, engine=engine) as conn:
        rows = (
            conn.execute(
                text(
                    """
                SELECT p.*, st.name AS state_name
                FROM app.proposals p
                LEFT JOIN core.states st ON st.state_id = p.state_id
                ORDER BY p.updated_at DESC NULLS LAST, p.proposal_id;
                """
                )
            )
            .mappings()
            .fetchall()
        )
    return [_row_to_proposal(r) for r in rows]


def get_proposal(
    user: AuthUser,
    proposal_id: str,
    *,
    engine: Engine | None = None,
) -> ProposalOut:
    """Fetch a single proposal under RLS (404 if hidden or missing)."""
    with rls_transaction(user, engine=engine) as conn:
        row = (
            conn.execute(
                text(
                    """
                SELECT p.*, st.name AS state_name
                FROM app.proposals p
                LEFT JOIN core.states st ON st.state_id = p.state_id
                WHERE p.proposal_id = CAST(:pid AS uuid);
                """
                ),
                {"pid": proposal_id},
            )
            .mappings()
            .fetchone()
        )
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proposal not found")
    return _row_to_proposal(row)


def update_proposal(
    user: AuthUser,
    proposal_id: str,
    req: ProposalUpdateRequest,
    *,
    engine: Engine | None = None,
) -> ProposalOut:
    """Update a state's draft proposal. Explicitly rejects MHI and cross-state edits."""
    if user.role == "mhi":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="MHI users cannot edit state proposals",
        )
    with rls_transaction(user, engine=engine) as conn:
        cur = (
            conn.execute(
                text(
                    """
                SELECT p.*, st.name AS state_name
                FROM app.proposals p
                LEFT JOIN core.states st ON st.state_id = p.state_id
                WHERE p.proposal_id = CAST(:pid AS uuid);
                """
                ),
                {"pid": proposal_id},
            )
            .mappings()
            .fetchone()
        )
        if cur is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proposal not found")
        if str(cur["status"]) != "draft":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot modify proposal in status '{cur['status']}'",
            )
        new_fy = req.fiscal_year if req.fiscal_year is not None else str(cur["fiscal_year"])
        new_amt = (
            req.requested_amount
            if req.requested_amount is not None
            else float(cur["requested_amount"])
        )
        new_payload = req.payload if req.payload is not None else cur["payload"]
        conn.execute(
            text(
                """
                UPDATE app.proposals
                SET fiscal_year = :fy,
                    requested_amount = :amt,
                    payload = CAST(:payload AS jsonb),
                    updated_at = now()
                WHERE proposal_id = CAST(:pid AS uuid);
                """
            ),
            {
                "pid": proposal_id,
                "fy": new_fy,
                "amt": new_amt,
                "payload": json.dumps(new_payload),
            },
        )
        write_audit_log(
            conn,
            user_id=user.user_id,
            action="update_proposal",
            entity="proposal",
            entity_id=proposal_id,
            details={"fiscal_year": new_fy, "requested_amount": new_amt},
        )
        updated = (
            conn.execute(
                text(
                    """
                SELECT p.*, st.name AS state_name
                FROM app.proposals p
                LEFT JOIN core.states st ON st.state_id = p.state_id
                WHERE p.proposal_id = CAST(:pid AS uuid);
                """
                ),
                {"pid": proposal_id},
            )
            .mappings()
            .one()
        )
    return _row_to_proposal(updated)


def submit_proposal(
    user: AuthUser,
    proposal_id: str,
    *,
    engine: Engine | None = None,
) -> ProposalOut:
    if user.role == "mhi":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="MHI users cannot submit a state's proposal",
        )
    with rls_transaction(user, engine=engine) as conn:
        cur = (
            conn.execute(
                text(
                    "SELECT proposal_id, status FROM app.proposals WHERE proposal_id = CAST(:pid AS uuid);"
                ),
                {"pid": proposal_id},
            )
            .mappings()
            .fetchone()
        )
        if cur is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proposal not found")
        if str(cur["status"]) != "draft":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Proposal already in status '{cur['status']}'",
            )
        conn.execute(
            text(
                """
                UPDATE app.proposals
                SET status = 'submitted',
                    submitted_by = CAST(:uid AS uuid),
                    submitted_at = now(),
                    updated_at = now()
                WHERE proposal_id = CAST(:pid AS uuid);
                """
            ),
            {"pid": proposal_id, "uid": user.user_id},
        )
        write_audit_log(
            conn,
            user_id=user.user_id,
            action="submit_proposal",
            entity="proposal",
            entity_id=proposal_id,
            details={"new_status": "submitted"},
        )
        row = (
            conn.execute(
                text(
                    """
                SELECT p.*, st.name AS state_name
                FROM app.proposals p
                LEFT JOIN core.states st ON st.state_id = p.state_id
                WHERE p.proposal_id = CAST(:pid AS uuid);
                """
                ),
                {"pid": proposal_id},
            )
            .mappings()
            .one()
        )
    return _row_to_proposal(row)


def get_mhi_proposals(user: AuthUser, *, engine: Engine | None = None) -> MHIProposalsResponse:
    if user.role not in {"mhi", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="MHI or admin role required"
        )
    with rls_transaction(user, engine=engine) as conn:
        rows = (
            conn.execute(
                text(
                    """
                SELECT p.*, st.name AS state_name, st.code AS state_code
                FROM app.proposals p
                JOIN core.states st ON st.state_id = p.state_id
                ORDER BY st.name, p.submitted_at DESC NULLS LAST;
                """
                )
            )
            .mappings()
            .fetchall()
        )

    proposals = [_row_to_proposal(r) for r in rows]
    by_state_map: dict[str, dict[str, Any]] = {}
    for r in rows:
        sid = str(r["state_id"])
        entry = by_state_map.setdefault(
            sid,
            {
                "state_id": sid,
                "state_name": str(r["state_name"]),
                "state_code": str(r["state_code"]) if r["state_code"] else None,
                "proposal_count": 0,
                "total_requested_amount": 0.0,
                "by_status": {},
            },
        )
        entry["proposal_count"] += 1
        entry["total_requested_amount"] += float(r["requested_amount"])
        st = str(r["status"])
        entry["by_status"][st] = entry["by_status"].get(st, 0) + 1

    return MHIProposalsResponse(
        total_proposals=len(proposals),
        total_requested_amount=sum(p.requested_amount for p in proposals),
        by_state=[MHIStateProposalSummary(**v) for v in by_state_map.values()],
        proposals=proposals,
    )


def create_budget_pool(
    user: AuthUser,
    req: BudgetPoolCreateRequest,
    *,
    engine: Engine | None = None,
) -> BudgetPoolOut:
    if user.role not in {"mhi", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="MHI or admin role required"
        )
    pool_id = str(uuid.uuid4())
    with rls_transaction(user, engine=engine) as conn:
        row = (
            conn.execute(
                text(
                    """
                INSERT INTO app.budget_pools (pool_id, fiscal_year, total_amount, entered_by)
                VALUES (CAST(:pool_id AS uuid), :fy, :amt, CAST(:uid AS uuid))
                RETURNING pool_id, fiscal_year, total_amount, entered_by, entered_at;
                """
                ),
                {
                    "pool_id": pool_id,
                    "fy": req.fiscal_year,
                    "amt": req.total_amount,
                    "uid": user.user_id,
                },
            )
            .mappings()
            .one()
        )
        write_audit_log(
            conn,
            user_id=user.user_id,
            action="create_budget_pool",
            entity="budget_pool",
            entity_id=pool_id,
            details={"fiscal_year": req.fiscal_year, "total_amount": req.total_amount},
        )
    return BudgetPoolOut(
        pool_id=str(row["pool_id"]),
        fiscal_year=str(row["fiscal_year"]),
        total_amount=float(row["total_amount"]),
        entered_by=str(row["entered_by"]) if row["entered_by"] else None,
        entered_at=row["entered_at"],
    )


def list_budget_pools(user: AuthUser, *, engine: Engine | None = None) -> list[BudgetPoolOut]:
    if user.role not in {"mhi", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="MHI or admin role required"
        )
    with rls_transaction(user, engine=engine) as conn:
        rows = (
            conn.execute(
                text(
                    "SELECT pool_id, fiscal_year, total_amount, entered_by, entered_at "
                    "FROM app.budget_pools ORDER BY entered_at DESC;"
                )
            )
            .mappings()
            .fetchall()
        )
    return [
        BudgetPoolOut(
            pool_id=str(r["pool_id"]),
            fiscal_year=str(r["fiscal_year"]),
            total_amount=float(r["total_amount"]),
            entered_by=str(r["entered_by"]) if r["entered_by"] else None,
            entered_at=r["entered_at"],
        )
        for r in rows
    ]


def create_allocation(
    user: AuthUser,
    req: AllocationCreateRequest,
    *,
    engine: Engine | None = None,
) -> AllocationOut:
    if user.role not in {"mhi", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="MHI or admin role required"
        )
    alloc_id = str(uuid.uuid4())
    shortlist_job_id = str(uuid.uuid4())
    with rls_transaction(user, engine=engine) as conn:
        pool = (
            conn.execute(
                text(
                    "SELECT pool_id, fiscal_year, total_amount FROM app.budget_pools WHERE pool_id = CAST(:pid AS uuid);"
                ),
                {"pid": req.pool_id},
            )
            .mappings()
            .fetchone()
        )
        if pool is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Budget pool not found"
            )

        used_amt = float(
            conn.execute(
                text(
                    "SELECT COALESCE(SUM(approved_amount), 0) FROM app.allocations WHERE pool_id = CAST(:pid AS uuid);"
                ),
                {"pid": req.pool_id},
            ).scalar_one()
        )
        if used_amt + req.approved_amount > float(pool["total_amount"]) + 1e-6:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Allocation exceeds budget pool remaining balance",
            )

        if req.proposal_id:
            prop = (
                conn.execute(
                    text(
                        "SELECT state_id, status FROM app.proposals WHERE proposal_id = CAST(:prid AS uuid);"
                    ),
                    {"prid": req.proposal_id},
                )
                .mappings()
                .fetchone()
            )
            if prop is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Proposal not found"
                )
            if str(prop["state_id"]) != req.state_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Proposal state_id does not match allocation state_id",
                )
            if str(prop["status"]) == "draft":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Cannot allocate funds to an unsubmitted draft proposal",
                )
            if str(prop["status"]) in {"submitted", "under_review"}:
                conn.execute(
                    text(
                        "UPDATE app.proposals SET status = 'accepted', updated_at = now() "
                        "WHERE proposal_id = CAST(:prid AS uuid);"
                    ),
                    {"prid": req.proposal_id},
                )

        ins = (
            conn.execute(
                text(
                    """
                INSERT INTO app.allocations (
                    allocation_id, pool_id, proposal_id, state_id, approved_amount, allocated_by
                )
                VALUES (
                    CAST(:aid AS uuid), CAST(:pool_id AS uuid), CAST(:prop_id AS uuid),
                    :sid, :amt, CAST(:uid AS uuid)
                )
                RETURNING allocation_id, pool_id, proposal_id, state_id, approved_amount, allocated_by, allocated_at;
                """
                ),
                {
                    "aid": alloc_id,
                    "pool_id": req.pool_id,
                    "prop_id": req.proposal_id,
                    "sid": req.state_id,
                    "amt": req.approved_amount,
                    "uid": user.user_id,
                },
            )
            .mappings()
            .one()
        )

        # Phase 8 Task 2: atomically enqueue shortlist_sites job in the same transaction
        conn.execute(
            text(
                """
                INSERT INTO app.jobs (job_id, job_type, payload, status)
                VALUES (
                    CAST(:jid AS uuid), 'shortlist_sites', CAST(:payload AS jsonb), 'queued'
                );
                """
            ),
            {
                "jid": shortlist_job_id,
                "payload": json.dumps(
                    {
                        "allocation_id": alloc_id,
                        "state_id": req.state_id,
                        "approved_amount": req.approved_amount,
                    }
                ),
            },
        )

        st_name = conn.execute(
            text("SELECT name FROM core.states WHERE state_id = :sid;"),
            {"sid": req.state_id},
        ).scalar_one_or_none()

        write_audit_log(
            conn,
            user_id=user.user_id,
            action="create_allocation",
            entity="allocation",
            entity_id=alloc_id,
            details={
                "pool_id": req.pool_id,
                "proposal_id": req.proposal_id,
                "state_id": req.state_id,
                "approved_amount": req.approved_amount,
                "shortlist_job_id": shortlist_job_id,
            },
        )
    return AllocationOut(
        allocation_id=str(ins["allocation_id"]),
        pool_id=str(ins["pool_id"]),
        proposal_id=str(ins["proposal_id"]) if ins["proposal_id"] else None,
        state_id=str(ins["state_id"]),
        state_name=str(st_name) if st_name else None,
        fiscal_year=str(pool["fiscal_year"]),
        approved_amount=float(ins["approved_amount"]),
        allocated_by=str(ins["allocated_by"]) if ins["allocated_by"] else None,
        allocated_at=ins["allocated_at"],
        shortlist_job_id=shortlist_job_id,
    )


def get_state_allocation(
    user: AuthUser,
    *,
    state_id_param: str | None = None,
    engine: Engine | None = None,
) -> StateAllocationResponse:
    if user.role == "state":
        if state_id_param and state_id_param != user.state_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="State user cannot inspect another state's allocation",
            )
        target_state = user.state_id
    else:
        target_state = state_id_param or user.state_id

    if not target_state:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="state_id query parameter required for non-state user",
        )

    with rls_transaction(user, engine=engine) as conn:
        st_name = conn.execute(
            text("SELECT name FROM core.states WHERE state_id = :sid;"),
            {"sid": target_state},
        ).scalar_one_or_none()
        rows = (
            conn.execute(
                text(
                    """
                SELECT a.*, bp.fiscal_year, st.name AS state_name
                FROM app.allocations a
                JOIN app.budget_pools bp ON bp.pool_id = a.pool_id
                LEFT JOIN core.states st ON st.state_id = a.state_id
                WHERE a.state_id = :sid
                ORDER BY a.allocated_at DESC;
                """
                ),
                {"sid": target_state},
            )
            .mappings()
            .fetchall()
        )

    allocs = [
        AllocationOut(
            allocation_id=str(r["allocation_id"]),
            pool_id=str(r["pool_id"]),
            proposal_id=str(r["proposal_id"]) if r["proposal_id"] else None,
            state_id=str(r["state_id"]),
            state_name=str(r["state_name"]) if r["state_name"] else None,
            fiscal_year=str(r["fiscal_year"]),
            approved_amount=float(r["approved_amount"]),
            allocated_by=str(r["allocated_by"]) if r["allocated_by"] else None,
            allocated_at=r["allocated_at"],
        )
        for r in rows
    ]
    return StateAllocationResponse(
        state_id=target_state,
        state_name=str(st_name) if st_name else None,
        total_approved_amount=sum(a.approved_amount for a in allocs),
        allocations=allocs,
    )


def list_sites(user: AuthUser, *, engine: Engine | None = None) -> list[SiteOut]:
    with rls_transaction(user, engine=engine) as conn:
        rows = (
            conn.execute(
                text(
                    """
                SELECT
                    s.site_id, s.allocation_id, s.state_id, s.candidate_id,
                    s.district_id, s.site_name,
                    ST_Y(s.geom) AS latitude, ST_X(s.geom) AS longitude,
                    s.status, s.estimated_cost_inr, s.planned_config, s.reasoning_scores,
                    d.file_path AS dpr_path,
                    s.completed_at, s.completed_by, s.station_id
                FROM app.sites s
                LEFT JOIN app.dprs d ON d.site_id = s.site_id
                ORDER BY s.created_at DESC NULLS LAST, s.site_id;
                """
                )
            )
            .mappings()
            .fetchall()
        )
    return [_row_to_site(r) for r in rows]


def get_site_dpr_path(
    user: AuthUser,
    site_id: str,
    *,
    engine: Engine | None = None,
) -> Path:
    with rls_transaction(user, engine=engine) as conn:
        row = conn.execute(
            text(
                """
                    SELECT d.file_path
                    FROM app.sites s
                    JOIN app.dprs d ON d.site_id = s.site_id
                    WHERE s.site_id = CAST(:sid AS uuid);
                    """
            ),
            {"sid": site_id},
        ).fetchone()
    if row is None or not row[0]:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="DPR not found for site")
    p = Path(str(row[0]))
    if not p.is_absolute():
        p = Path(__file__).resolve().parents[1] / p
    if not p.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="DPR PDF file missing on disk"
        )
    return p


def create_site(
    user: AuthUser,
    req: SiteCreateRequest,
    *,
    engine: Engine | None = None,
) -> SiteOut:
    if user.role == "mhi":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only state/admin users can create deployment sites",
        )
    site_id = str(uuid.uuid4())
    with rls_transaction(user, engine=engine) as conn:
        alloc = (
            conn.execute(
                text(
                    "SELECT state_id FROM app.allocations WHERE allocation_id = CAST(:aid AS uuid);"
                ),
                {"aid": req.allocation_id},
            )
            .mappings()
            .fetchone()
        )
        if alloc is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Allocation not found",
            )
        target_state = str(alloc["state_id"])
        row = (
            conn.execute(
                text(
                    """
                INSERT INTO app.sites (
                    site_id, allocation_id, state_id, candidate_id, geom, status
                )
                VALUES (
                    CAST(:site_id AS uuid), CAST(:aid AS uuid), :sid, :cid,
                    ST_SetSRID(ST_MakePoint(:lon, :lat), 4326), :status
                )
                RETURNING
                    site_id, allocation_id, state_id, candidate_id,
                    district_id, site_name,
                    ST_Y(geom) AS latitude, ST_X(geom) AS longitude,
                    status, estimated_cost_inr, planned_config, reasoning_scores,
                    completed_at, completed_by, station_id;
                """
                ),
                {
                    "site_id": site_id,
                    "aid": req.allocation_id,
                    "sid": target_state,
                    "cid": req.candidate_id,
                    "lat": req.latitude,
                    "lon": req.longitude,
                    "status": req.status,
                },
            )
            .mappings()
            .one()
        )
        write_audit_log(
            conn,
            user_id=user.user_id,
            action="create_site",
            entity="site",
            entity_id=site_id,
            details={"allocation_id": req.allocation_id, "state_id": target_state},
        )
    return _row_to_site(row)


def update_site_status(
    user: AuthUser,
    site_id: str,
    req: SiteStatusUpdateRequest,
    *,
    engine: Engine | None = None,
) -> SiteOut:
    """Transition site status (state user only, own state only, strict transitions, idempotent completion)."""
    if user.role != "state":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only state nodal officers may update deployment site status",
        )
    with rls_transaction(user, engine=engine) as conn:
        cur = (
            conn.execute(
                text(
                    """
                SELECT s.site_id, s.allocation_id, s.state_id, s.candidate_id,
                       s.district_id, s.site_name,
                       ST_Y(s.geom) AS latitude, ST_X(s.geom) AS longitude,
                       s.status, s.estimated_cost_inr, s.planned_config, s.reasoning_scores,
                       s.completed_at, s.completed_by, s.station_id,
                       d.file_path AS dpr_path
                FROM app.sites s
                LEFT JOIN app.dprs d ON d.site_id = s.site_id
                WHERE s.site_id = CAST(:sid AS uuid);
                """
                ),
                {"sid": site_id},
            )
            .mappings()
            .fetchone()
        )
        if cur is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Site not found")

        cur_status = str(cur["status"])
        # Task 5 Idempotency: repeated PATCH completed returns existing completed site with no duplicate writes
        if cur_status == "completed" and req.status == "completed":
            return _row_to_site(cur)

        expected_next = ALLOWED_SITE_TRANSITIONS.get(cur_status)
        if expected_next != req.status:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Invalid site status transition '{cur_status}' -> '{req.status}'. "
                    f"Next valid status is '{expected_next}'."
                ),
            )

        station_id = cur["station_id"]
        if req.status == "completed":
            lat = float(cur["latitude"])
            lon = float(cur["longitude"])
            op_id, _ = canonicalise_operator(NODAL_CANONICAL_OPERATOR)
            conn.execute(
                text(
                    """
                    INSERT INTO core.operators (operator_id, name_canonical, ownership)
                    VALUES (:op_id, :op_name, 'govt')
                    ON CONFLICT (operator_id) DO NOTHING;
                    """
                ),
                {"op_id": op_id, "op_name": NODAL_CANONICAL_OPERATOR},
            )

            if station_id is None:
                # Exact same deterministic hash rule as the pipeline
                station_id = deterministic_station_id(lat, lon, NODAL_CANONICAL_OPERATOR)

            dist_id = cur["district_id"]
            if dist_id is None:
                dist_id = conn.execute(
                    text(
                        """
                        SELECT district_id FROM core.districts
                        WHERE ST_Contains(geom, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326))
                        LIMIT 1;
                        """
                    ),
                    {"lon": lon, "lat": lat},
                ).scalar_one_or_none()

            conn.execute(
                text(
                    """
                    INSERT INTO core.stations (
                        station_id, operator_id, name, state_id, district_id, geom,
                        source, status, first_seen, last_seen, missed_refreshes, geocode_quality
                    )
                    VALUES (
                        :station_id, :op_id, :sname, :state_id, :dist_id,
                        ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography,
                        'nodal_officer', 'completed_new', now(), now(), 0, 'exact'
                    )
                    ON CONFLICT (station_id) DO UPDATE
                    SET last_seen = now(),
                        status = CASE
                            WHEN core.stations.status = 'active' THEN 'active'
                            ELSE 'completed_new'
                        END;
                    """
                ),
                {
                    "station_id": station_id,
                    "op_id": op_id,
                    "sname": req.station_name
                    or (
                        str(cur["site_name"])
                        if cur.get("site_name")
                        else f"URJA-X Nodal Site {site_id[:8]}"
                    ),
                    "state_id": str(cur["state_id"]),
                    "dist_id": dist_id,
                    "lon": lon,
                    "lat": lat,
                },
            )

            planned = _as_dict(cur.get("planned_config"))
            planned_units = list(planned.get("units", []))
            if not planned_units:
                planned_units = [
                    {
                        "charger_type": "AC_7_4",
                        "connector_type": "TYPE2",
                        "power_kw": 7.4,
                        "count": 1,
                    }
                ]
            for u in planned_units:
                ctype = str(u.get("connector_type", "CCS2"))
                pkw = float(u.get("power_kw", 7.4))
                cnt = int(u.get("count", 1))
                uid = deterministic_unit_id(
                    station_id, ctype, pkw, pkw, cnt, str(u.get("charger_type", ctype)), f"{pkw} kW"
                )
                conn.execute(
                    text(
                        """
                        INSERT INTO core.charger_units (
                            unit_id, station_id, connector_type, charger_rating_kw,
                            connector_rating_kw, connector_count, raw_text_charger_type,
                            raw_text_rating, source
                        )
                        VALUES (
                            :uid, :sid, :ctype, :pkw, :pkw, :cnt, :raw_t, :raw_r, 'nodal_officer'
                        )
                        ON CONFLICT (unit_id) DO UPDATE
                        SET connector_count = EXCLUDED.connector_count,
                            charger_rating_kw = EXCLUDED.charger_rating_kw;
                        """
                    ),
                    {
                        "uid": uid,
                        "sid": station_id,
                        "ctype": ctype,
                        "pkw": pkw,
                        "cnt": cnt,
                        "raw_t": str(u.get("charger_type", ctype)),
                        "raw_r": f"{pkw} kW",
                    },
                )

            conn.execute(
                text(
                    """
                    INSERT INTO core.station_source_links (
                        station_id, source, source_record_ref, first_seen, last_seen
                    )
                    VALUES (:sid, 'nodal_officer', :ref, now(), now())
                    ON CONFLICT (station_id, source, source_record_ref) DO UPDATE
                    SET last_seen = now();
                    """
                ),
                {"sid": station_id, "ref": f"site:{site_id}"},
            )

            row = (
                conn.execute(
                    text(
                        """
                    UPDATE app.sites
                    SET status = 'completed',
                        completed_at = now(),
                        completed_by = CAST(:uid AS uuid),
                        station_id = :station_id
                    WHERE site_id = CAST(:sid AS uuid)
                    RETURNING
                        site_id, allocation_id, state_id, candidate_id,
                        district_id, site_name,
                        ST_Y(geom) AS latitude, ST_X(geom) AS longitude,
                        status, estimated_cost_inr, planned_config, reasoning_scores,
                        completed_at, completed_by, station_id;
                    """
                    ),
                    {"sid": site_id, "uid": user.user_id, "station_id": station_id},
                )
                .mappings()
                .one()
            )

            conn.execute(
                text(
                    """
                    INSERT INTO app.jobs (job_id, job_type, payload, status)
                    VALUES (
                        CAST(:jid AS uuid), 'recompute_state', CAST(:payload AS jsonb), 'queued'
                    );
                    """
                ),
                {
                    "jid": str(uuid.uuid4()),
                    "payload": json.dumps(
                        {
                            "state_id": str(cur["state_id"]),
                            "site_id": site_id,
                            "station_id": station_id,
                        }
                    ),
                },
            )
        else:
            row = (
                conn.execute(
                    text(
                        """
                    UPDATE app.sites
                    SET status = :st
                    WHERE site_id = CAST(:sid AS uuid)
                    RETURNING
                        site_id, allocation_id, state_id, candidate_id,
                        district_id, site_name,
                        ST_Y(geom) AS latitude, ST_X(geom) AS longitude,
                        status, estimated_cost_inr, planned_config, reasoning_scores,
                        completed_at, completed_by, station_id;
                    """
                    ),
                    {"sid": site_id, "st": req.status},
                )
                .mappings()
                .one()
            )

        write_audit_log(
            conn,
            user_id=user.user_id,
            action="update_site_status",
            entity="site",
            entity_id=site_id,
            details={
                "old_status": cur_status,
                "new_status": req.status,
                "station_id": station_id,
            },
        )
    out = _row_to_site(row)
    if cur.get("dpr_path") and out.dpr_path is None:
        out = out.model_copy(update={"dpr_path": str(cur["dpr_path"])})
    if req.status == "completed":
        from evplan.recsys.service_helpers import invalidate_supply_cache

        invalidate_supply_cache(str(cur["state_id"]))
    return out


def trigger_recommendation_run(
    req: RecommendRunRequest, *, engine: Engine | None = None
) -> RecommendRunResponse:
    """Execute v2 compliance-first + efficiency optimizer for a state and persist results."""
    try:
        res = run_state_placement_v2(
            req.state,
            req.budget,
            horizon_year=req.horizon,
            scenario=req.scenario,
            seed=req.seed,
            persist=req.persist,
            engine=engine,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return RecommendRunResponse(
        run_id=res.run_id,
        state_id=res.state_id,
        state=res.state_name,
        horizon_year=res.horizon_year,
        scenario=res.scenario,
        budget_inr=res.budget_inr,
        total_spend_inr=res.total_spend_inr,
        stage_a_sites=res.stage_a_sites,
        stage_b_sites=res.stage_b_sites,
        total_sites=len(res.sites),
        uncovered_urban_gaps=res.uncovered_urban_gaps,
        uncovered_highway_km=res.uncovered_highway_km,
        uncovered_hdv_km=res.uncovered_hdv_km,
        pilot_milp_gap=res.pilot_milp_gap.__dict__ if res.pilot_milp_gap else None,
        runtime_seconds=res.runtime_seconds,
    )


def list_recommendation_sites(
    run_id: str, *, engine: Engine | None = None
) -> list[Any]:
    """Fetch ordered `RecommendedSite` list for `run_id`."""
    from evplan.recsys.service_helpers import get_recommendation_run_sites

    try:
        _, sites = get_recommendation_run_sites(run_id, engine=engine)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return sites


def export_recommendation_run(
    run_id: str, fmt: str, *, engine: Engine | None = None
) -> tuple[str | dict[str, Any] | list[DprSiteExportOut], str]:
    """Export `run_id` recommendations + offline DPR specs as CSV, GeoJSON, or DPR JSON."""
    from evplan.recsys.service_helpers import (
        build_dpr_export_rows,
        dpr_rows_to_csv,
        dpr_rows_to_geojson,
        get_recommendation_run_sites,
    )

    eng = engine or get_engine()
    try:
        run_meta, sites = get_recommendation_run_sites(run_id, engine=eng)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    dpr_rows = build_dpr_export_rows(run_meta, sites, engine=eng)
    if fmt == "csv":
        return dpr_rows_to_csv(dpr_rows), "text/csv"
    if fmt == "geojson":
        return dpr_rows_to_geojson(dpr_rows, sites), "application/geo+json"
    return [DprSiteExportOut.model_validate(r) for r in dpr_rows], "application/json"


def get_state_gaps_service(
    state_key: str,
    *,
    horizon_year: int = 2030,
    limit: int = 1200,
    engine: Engine | None = None,
) -> dict[str, Any]:
    """Return demand_hexes, gap_hexes, and policy_gaps GeoJSON FeatureCollections for a state."""
    from evplan.recsys.service_helpers import get_state_gaps_layers

    try:
        return get_state_gaps_layers(
            state_key, horizon_year=horizon_year, limit=limit, engine=engine
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


def get_state_compliance_service(
    state_key: str, *, engine: Engine | None = None
) -> dict[str, Any]:
    """Return state compliance scorecard + latest recommendation summary."""
    from evplan.recsys.service_helpers import get_state_compliance_report

    try:
        return get_state_compliance_report(state_key, engine=engine)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


def get_data_quality_summary(*, engine: Engine | None = None) -> DataQualityResponse:
    """Return latest DB data-quality report + report file path."""
    eng = engine or get_engine()
    with eng.connect() as conn:
        row = (
            conn.execute(
                text(
                    """
                SELECT run_id, run_at, report, report_path
                FROM core.data_quality_runs
                ORDER BY run_at DESC
                LIMIT 1;
                """
                )
            )
            .mappings()
            .fetchone()
        )
    if row is not None:
        raw_rep = row["report"]
        rep_dict = dict(raw_rep) if isinstance(raw_rep, dict) else json.loads(str(raw_rep))
        return DataQualityResponse(
            run_id=str(row["run_id"]),
            run_at=row["run_at"],
            report_path=str(row["report_path"])
            if row["report_path"]
            else rep_dict.get("report_path"),
            report=rep_dict,
        )

    fallback = (
        Path(__file__).resolve().parents[1] / "data" / "quality" / "latest_data_quality_report.json"
    )
    if fallback.exists():
        data = json.loads(fallback.read_text(encoding="utf-8"))
        return DataQualityResponse(
            run_id=data.get("run_id"),
            report_path="data/quality/latest_data_quality_report.json",
            report=data,
        )
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail="No data quality report found"
    )


def get_data_quality_dashboard(*, engine: Engine | None = None) -> dict[str, Any]:
    """Return structured dashboard metrics: freshness, row counts, quarantine, dedupe, station status, EV gaps."""
    from pipeline.quality.report import generate_data_quality_report

    eng = engine or get_engine()
    try:
        cur = get_data_quality_summary(engine=eng)
        rep = dict(cur.report)
    except HTTPException:
        rep = {}

    required = {
        "freshness_per_source",
        "core_row_counts",
        "quarantine",
        "dedupe_merges",
        "station_status_and_changes",
        "ev_reconciliation",
    }
    if not required <= set(rep.keys()):
        rep = generate_data_quality_report(engine=eng, write_to_db=False)
    return {
        "generated_at": rep.get("generated_at"),
        "report_path": rep.get("report_path"),
        "freshness_per_source": rep.get("freshness_per_source", {}),
        "core_row_counts": rep.get("core_row_counts", {}),
        "quarantine": rep.get("quarantine", {}),
        "dedupe_merges": rep.get("dedupe_merges", {}),
        "station_status_and_changes": rep.get("station_status_and_changes", {}),
        "ev_reconciliation": rep.get("ev_reconciliation", {}),
    }
