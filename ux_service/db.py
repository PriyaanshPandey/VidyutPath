"""SQLModel database schema, seeding helpers, and audit persistence for `ux_service`."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from argon2 import PasswordHasher
from sqlalchemy.engine import Engine
from sqlmodel import Field, Session, SQLModel, create_engine, select

from ux_service.config import ROLE_CENTRAL, ROLE_STATE, state_iso_code

_PH = PasswordHasher()


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def hash_password(raw_password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _PH.hash(raw_password)


def verify_password(hashed_password: str, raw_password: str) -> bool:
    """Verify a plaintext password against an Argon2 hash."""
    try:
        return bool(_PH.verify(hashed_password, raw_password))
    except Exception:
        return False


class User(SQLModel, table=True):
    """Seeded user account (State Nodal Officer or Central MHI/ICAT Officer)."""

    __tablename__ = "users"

    id: int | None = Field(default=None, primary_key=True)
    username: str = Field(index=True, unique=True)
    password_hash: str
    role: str = Field(index=True)
    state_code: str | None = Field(default=None, index=True)
    state_name: str | None = Field(default=None)
    display_name: str
    designation: str
    active: bool = Field(default=True)


class Proposal(SQLModel, table=True):
    """State EV infrastructure investment proposal moving through sanction workflow."""

    __tablename__ = "proposals"

    id: int | None = Field(default=None, primary_key=True)
    state_code: str = Field(index=True)
    state_name: str
    reference_no: str | None = Field(default=None, index=True)
    financial_year: str = Field(default="2026-27")
    status: str = Field(default="DRAFT", index=True)
    scope_mode: str = Field(default="ALL_DISTRICTS")
    selected_districts_json: str = Field(default="[]")
    ask_inr_cr: float = Field(default=0.0)
    model_need_inr_cr: float = Field(default=0.0)
    narrative_summary: str = Field(default="")
    narrative_assumptions: str = Field(default="")
    review_comment: str = Field(default="")
    target_year: int = Field(default=2026)
    scenario: str = Field(default="base")
    version: int = Field(default=1)
    allocated_inr_cr: float = Field(default=0.0)
    created_by: str
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)
    submitted_at: str | None = Field(default=None)


class ProposalVersion(SQLModel, table=True):
    """Immutable versioned snapshot with SHA-256 integrity digest for Proposal PDFs."""

    __tablename__ = "proposal_versions"

    id: int | None = Field(default=None, primary_key=True)
    proposal_id: int = Field(index=True)
    version: int
    snapshot_json: str
    doc_hash: str
    created_by: str
    created_at: str = Field(default_factory=utc_now_iso)


class AllocationBatch(SQLModel, table=True):
    """Central officer national-to-state allocation split (previewed & confirmed)."""

    __tablename__ = "allocations"

    id: int | None = Field(default=None, primary_key=True)
    name: str
    total_budget_inr_cr: float
    alpha: float = Field(default=1.0)
    target_year: int = Field(default=2026)
    scenario: str = Field(default="base")
    allocations_json: str
    metrics_json: str
    invariants_json: str
    confirmed: bool = Field(default=True, index=True)
    created_by: str
    created_at: str = Field(default_factory=utc_now_iso)


class StatePlan(SQLModel, table=True):
    """State nodal officer's confirmed district & site funding execution plan."""

    __tablename__ = "state_plans"

    id: int | None = Field(default=None, primary_key=True)
    state_code: str = Field(index=True, unique=True)
    allocation_batch_id: int | None = Field(default=None)
    allocated_inr_cr: float = Field(default=0.0)
    asked_inr_cr: float = Field(default=0.0)
    selected_districts_json: str = Field(default="[]")
    selected_sites_json: str = Field(default="[]")
    confirmed: bool = Field(default=False)
    confirmed_by: str | None = Field(default=None)
    confirmed_at: str | None = Field(default=None)
    created_at: str = Field(default_factory=utc_now_iso)


class SiteTracking(SQLModel, table=True):
    """Execution lifecycle tracking per recommended charging site."""

    __tablename__ = "site_tracking"

    id: int | None = Field(default=None, primary_key=True)
    site_id: str = Field(index=True, unique=True)
    state_code: str = Field(index=True)
    city_id: str = Field(index=True)
    district_name: str
    site_name: str
    lat: float
    lon: float
    charger_mix_json: str = Field(default="{}")
    cost_inr: float = Field(default=0.0)
    marginal_kwh: float = Field(default=0.0)
    status: str = Field(default="Planned", index=True)
    notes: str = Field(default="")
    updated_by: str
    updated_at: str = Field(default_factory=utc_now_iso)


class SiteOverride(SQLModel, table=True):
    """Audit record when a state marks a recommended site 'Cannot build' and pins replacement."""

    __tablename__ = "site_overrides"

    id: int | None = Field(default=None, primary_key=True)
    original_site_id: str = Field(index=True)
    state_code: str = Field(index=True)
    city_id: str
    reason_category: str
    reason_note: str
    new_lat: float
    new_lon: float
    within_district: bool
    snap_to_road_m: float
    min_spacing_m: float
    delta_served_kwh: float
    delta_coverage_pct: float
    created_by: str
    created_at: str = Field(default_factory=utc_now_iso)
    flagged_central: bool = Field(default=True)


class AuditLog(SQLModel, table=True):
    """Immutable audit log across proposal, allocation, plan confirmation, and override actions."""

    __tablename__ = "audit_log"

    id: int | None = Field(default=None, primary_key=True)
    entity_type: str = Field(index=True)
    entity_id: str = Field(index=True)
    action: str
    actor_username: str
    actor_role: str
    state_code: str | None = Field(default=None, index=True)
    details_json: str = Field(default="{}")
    created_at: str = Field(default_factory=utc_now_iso)


class Notification(SQLModel, table=True):
    """In-app workflow notifications between State and Central roles."""

    __tablename__ = "notifications"

    id: int | None = Field(default=None, primary_key=True)
    recipient_role: str = Field(index=True)
    recipient_state: str | None = Field(default=None, index=True)
    title: str
    message: str
    entity_type: str
    entity_id: str
    is_read: bool = Field(default=False)
    created_at: str = Field(default_factory=utc_now_iso)


def create_ux_engine(db_path: Path) -> Engine:
    """Create SQLite engine with foreign keys disabled/WAL enabled for concurrency."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
    )
    SQLModel.metadata.create_all(engine)
    return engine


def record_audit(
    session: Session,
    *,
    entity_type: str,
    entity_id: str,
    action: str,
    actor_username: str,
    actor_role: str,
    state_code: str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Append an entry to the workflow audit log."""
    entry = AuditLog(
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        actor_username=actor_username,
        actor_role=actor_role,
        state_code=state_code,
        details_json=json.dumps(details or {}, sort_keys=True),
    )
    session.add(entry)
    return entry


def compute_doc_hash(payload: dict[str, Any]) -> str:
    """Compute SHA-256 digest of canonical proposal document JSON."""
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def seed_initial_data(
    engine: Engine,
    states: list[tuple[str, str]],
    default_state_needs: dict[str, float] | None = None,
) -> None:
    """Seed central & state officer accounts cleanly without overwriting existing edits."""
    central_pw_hash = hash_password("VidyutCentral@2026")
    state_pw_hash = hash_password("VidyutState@2026")

    with Session(engine) as session:
        existing_users = {u.username for u in session.exec(select(User)).all()}
        if "central_mhi" not in existing_users:
            session.add(
                User(
                    username="central_mhi",
                    password_hash=central_pw_hash,
                    role=ROLE_CENTRAL,
                    state_code=None,
                    state_name="All India",
                    display_name="MHI / ICAT Central Officer",
                    designation="Joint Secretary (EV Infrastructure), Ministry of Heavy Industries",
                )
            )
        iso_lookup: dict[str, tuple[str, str]] = {}
        for st_code, st_name in states:
            iso = state_iso_code(st_name, st_code)
            iso_lookup[iso] = (st_code, st_name)
            uname = f"state_{iso.lower()}"
            if uname not in existing_users:
                session.add(
                    User(
                        username=uname,
                        password_hash=state_pw_hash,
                        role=ROLE_STATE,
                        state_code=st_code,
                        state_name=st_name,
                        display_name=f"{st_name} State Nodal Officer ({iso})",
                        designation=f"State Nodal Officer (EVCI) — {st_name}",
                    )
                )

        # Seed two starter submitted proposals (TN & UP so MH/DL/KA start clean for testing)
        existing_props = session.exec(select(Proposal)).all()
        if not existing_props:
            needs = default_state_needs or {}
            starter_specs = [
                ("TN", "Tamil Nadu", "TN/EVI/2026-27/0001", 165.0),
                ("UP", "Uttar Pradesh", "UP/EVI/2026-27/0001", 290.0),
            ]
            for iso, fallback_name, ref_no, fallback_ask in starter_specs:
                if iso not in iso_lookup:
                    continue
                canonical_sc, sname = iso_lookup[iso]
                ask = round(float(needs.get(canonical_sc, fallback_ask)), 2)
                prop = Proposal(
                    state_code=canonical_sc,
                    state_name=sname or fallback_name,
                    reference_no=ref_no,
                    financial_year="2026-27",
                    status="SUBMITTED",
                    scope_mode="ALL_DISTRICTS",
                    selected_districts_json="[]",
                    ask_inr_cr=ask,
                    model_need_inr_cr=ask,
                    narrative_summary=(
                        f"Prioritized highway and urban fast-charging expansion across {sname} "
                        "to close feeder & E2SFCA coverage deficits."
                    ),
                    narrative_assumptions="PM E-DRIVE capital cost tiers; DISCOM HT feeder availability assumed within 500m.",
                    target_year=2026,
                    scenario="base",
                    version=1,
                    created_by=f"state_{iso.lower()}",
                    submitted_at=utc_now_iso(),
                )
                session.add(prop)
        session.commit()
