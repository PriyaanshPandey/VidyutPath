"""PostgreSQL session & Row-Level Security (RLS) transaction helpers + audit log writer."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from api.auth import AuthUser
from db.connection import get_engine


@contextmanager
def rls_transaction(
    user: AuthUser | None = None,
    *,
    engine: Engine | None = None,
) -> Iterator[Connection]:
    """Open a DB transaction scoped under unprivileged role `urjax_app` + RLS session vars.

    PostgreSQL superusers bypass RLS even with FORCE ROW LEVEL SECURITY, so switching
    to `urjax_app` inside each request transaction ensures defence-in-depth RLS
    enforcement on app.proposals, app.allocations, and app.sites.
    """
    eng = engine or get_engine()
    role_val = user.role if user is not None else "anonymous"
    state_val = (user.state_id or "") if user is not None else ""
    uid_val = user.user_id if user is not None else ""

    with eng.begin() as conn:
        conn.execute(text("SET LOCAL ROLE urjax_app;"))
        conn.execute(
            text("SELECT set_config('app.current_role', :role, true);"),
            {"role": role_val},
        )
        conn.execute(
            text("SELECT set_config('app.current_state_id', :sid, true);"),
            {"sid": state_val},
        )
        conn.execute(
            text("SELECT set_config('app.current_user_id', :uid, true);"),
            {"uid": uid_val},
        )
        yield conn


def write_audit_log(
    conn: Connection,
    *,
    user_id: str | None,
    action: str,
    entity: str,
    entity_id: str,
    details: dict[str, Any] | None = None,
) -> int:
    """Append an immutable audit entry inside the active transaction."""
    row_id = conn.execute(
        text(
            """
            INSERT INTO app.audit_log (user_id, action, entity, entity_id, details)
            VALUES (CAST(:uid AS uuid), :action, :entity, :entity_id, CAST(:details AS jsonb))
            RETURNING id;
            """
        ),
        {
            "uid": user_id,
            "action": action,
            "entity": entity,
            "entity_id": entity_id,
            "details": json.dumps(details or {}, default=str),
        },
    ).scalar_one()
    return int(row_id)
