"""FastAPI authentication and role-based access control dependencies."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import text

from api.auth import AuthUser, decode_token
from api.db import rls_transaction

_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> AuthUser:
    """Validate Bearer JWT access token and resolve active user from app.users."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided",
        )
    claims = decode_token(credentials.credentials, expected_type="access")
    uid = str(claims["sub"])

    with rls_transaction(None) as conn:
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
            detail="User not found or inactive",
        )

    role = str(row["role"])
    if role not in {"state", "mhi", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid role")

    return AuthUser(
        user_id=str(row["user_id"]),
        email=str(row["email"]),
        role=role,  # type: ignore[arg-type]
        state_id=str(row["state_id"]) if row["state_id"] is not None else None,
        full_name=str(row["full_name"]) if row["full_name"] is not None else None,
    )


def require_roles(*allowed_roles: str) -> Callable[[AuthUser], AuthUser]:
    """Dependency enforcing that the authenticated user has one of `allowed_roles`."""

    def _checker(user: Annotated[AuthUser, Depends(get_current_user)]) -> AuthUser:
        if user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role}' is not permitted; required one of {list(allowed_roles)}",
            )
        return user

    return _checker
