"""Idempotent seed script for demo MHI, State (MH & KA), and Admin users + demo proposals."""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import text
from sqlalchemy.engine import Engine

from api.auth import hash_password
from api.db import write_audit_log
from db.connection import get_engine

REPO_ROOT = Path(__file__).resolve().parents[1]


def _require_env(key: str) -> str:
    val = os.environ.get(key, "").strip()
    if not val:
        raise RuntimeError(
            f"Missing required environment variable '{key}' for demo user seed. "
            "Set it in .env (see .env.example)."
        )
    return val


def seed_demo_users_and_proposals(engine: Engine | None = None) -> dict[str, object]:
    """Seed 1 Admin, 1 MHI, 2 State users (Maharashtra & Karnataka) + 2 demo proposals idempotently."""
    load_dotenv(REPO_ROOT / ".env", override=False)

    pw_admin = _require_env("DEMO_ADMIN_PASSWORD")
    pw_mhi = _require_env("DEMO_MHI_PASSWORD")
    pw_mh = _require_env("DEMO_STATE_MH_PASSWORD")
    pw_ka = _require_env("DEMO_STATE_KA_PASSWORD")

    eng = engine or get_engine()
    with eng.begin() as conn:
        mh_id = conn.execute(
            text("SELECT state_id FROM core.states WHERE name = 'Maharashtra' LIMIT 1;")
        ).scalar_one()
        ka_id = conn.execute(
            text("SELECT state_id FROM core.states WHERE name = 'Karnataka' LIMIT 1;")
        ).scalar_one()

        users_spec = [
            ("admin@urjax.gov.in", pw_admin, "admin", None, "URJA-X Platform Admin"),
            ("mhi.officer@urjax.gov.in", pw_mhi, "mhi", None, "MHI Central Nodal Officer"),
            (
                "nodal.mh@urjax.gov.in",
                pw_mh,
                "state",
                str(mh_id),
                "Maharashtra State Nodal Officer",
            ),
            ("nodal.ka@urjax.gov.in", pw_ka, "state", str(ka_id), "Karnataka State Nodal Officer"),
        ]

        user_ids: dict[str, str] = {}
        for email, raw_pw, role, state_id, full_name in users_spec:
            existing_uid = conn.execute(
                text("SELECT user_id FROM app.users WHERE lower(email) = :email;"),
                {"email": email},
            ).scalar_one_or_none()
            pw_hash = hash_password(raw_pw)
            if existing_uid is None:
                uid = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"urjax.demo.{email}"))
                conn.execute(
                    text(
                        """
                        INSERT INTO app.users (user_id, email, password_hash, role, state_id, full_name, is_active)
                        VALUES (CAST(:uid AS uuid), :email, :pw_hash, :role, :sid, :full_name, true);
                        """
                    ),
                    {
                        "uid": uid,
                        "email": email,
                        "pw_hash": pw_hash,
                        "role": role,
                        "sid": state_id,
                        "full_name": full_name,
                    },
                )
            else:
                uid = str(existing_uid)
                conn.execute(
                    text(
                        """
                        UPDATE app.users
                        SET password_hash = :pw_hash,
                            role = :role,
                            state_id = :sid,
                            full_name = :full_name,
                            is_active = true
                        WHERE user_id = CAST(:uid AS uuid);
                        """
                    ),
                    {
                        "uid": uid,
                        "pw_hash": pw_hash,
                        "role": role,
                        "sid": state_id,
                        "full_name": full_name,
                    },
                )
            user_ids[email] = uid

        # Seed 2 deterministic demo proposals (one submitted for MH, one draft for KA)
        demo_proposals = [
            (
                str(uuid.uuid5(uuid.NAMESPACE_DNS, "urjax.demo.proposal.mh.2026-27")),
                str(mh_id),
                "2026-27",
                45000000.00,
                "submitted",
                user_ids["nodal.mh@urjax.gov.in"],
                {
                    "title": "Maharashtra PM E-DRIVE Expressways & Urban Corridors",
                    "target_stations": 35,
                    "districts": ["Mumbai Suburban", "Pune", "Nagpur"],
                },
            ),
            (
                str(uuid.uuid5(uuid.NAMESPACE_DNS, "urjax.demo.proposal.ka.2026-27")),
                str(ka_id),
                "2026-27",
                32000000.00,
                "draft",
                None,
                {
                    "title": "Karnataka Bengaluru-Mysuru & IT Corridor Fast Chargers",
                    "target_stations": 24,
                    "districts": ["Bengaluru Urban", "Mysuru"],
                },
            ),
        ]

        for pid, sid, fy, amt, st, sub_by, payload in demo_proposals:
            conn.execute(
                text(
                    """
                    INSERT INTO app.proposals (
                        proposal_id, state_id, fiscal_year, requested_amount, status, payload,
                        submitted_by, submitted_at, updated_at
                    )
                    VALUES (
                        CAST(:pid AS uuid), :sid, :fy, :amt, :st, CAST(:payload AS jsonb),
                        CAST(:sub_by AS uuid), CASE WHEN :st = 'submitted' THEN now() ELSE NULL END, now()
                    )
                    ON CONFLICT (proposal_id) DO NOTHING;
                    """
                ),
                {
                    "pid": pid,
                    "sid": sid,
                    "fy": fy,
                    "amt": amt,
                    "st": st,
                    "payload": json.dumps(payload),
                    "sub_by": sub_by,
                },
            )

        write_audit_log(
            conn,
            user_id=user_ids["admin@urjax.gov.in"],
            action="seed_demo_data",
            entity="users_and_proposals",
            entity_id="demo_seed",
            details={"users_count": len(user_ids), "proposals_count": len(demo_proposals)},
        )

    return {
        "users_seeded": list(user_ids.keys()),
        "states": {"MH": str(mh_id), "KA": str(ka_id)},
        "proposals_seeded": [p[0] for p in demo_proposals],
    }


def main() -> int:
    res = seed_demo_users_and_proposals()
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
