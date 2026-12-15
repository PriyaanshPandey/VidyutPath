"""Cookie-backed JWT authentication, 30-min idle expiry, and strict RBAC guards."""

from __future__ import annotations

import time
from dataclasses import dataclass

import jwt
from fastapi import HTTPException, Request, Response, status
from sqlmodel import Session, select

from ux_service.config import ROLE_CENTRAL, ROLE_STATE, UXSettings
from ux_service.db import User, verify_password


@dataclass(frozen=True)
class AuthenticatedUser:
    """Verified user principal extracted from short-lived session JWT."""

    username: str
    role: str
    state_code: str | None
    state_name: str | None
    display_name: str
    designation: str


def issue_session_cookie(
    response: Response,
    user: User,
    settings: UXSettings,
    *,
    last_activity: int | None = None,
) -> None:
    """Mint a short-lived signed JWT and attach it as an httpOnly session cookie."""
    now = int(time.time())
    payload = {
        "sub": user.username,
        "role": user.role,
        "state_code": user.state_code,
        "state_name": user.state_name,
        "display_name": user.display_name,
        "designation": user.designation,
        "iat": now,
        "last_activity": last_activity or now,
        "exp": now + settings.idle_timeout_sec,
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm="HS256")
    response.set_cookie(
        key=settings.cookie_name,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.secure_cookie,
        max_age=settings.idle_timeout_sec,
        path="/",
    )


def clear_session_cookie(response: Response, settings: UXSettings) -> None:
    """Clear the authentication session cookie."""
    response.delete_cookie(key=settings.cookie_name, path="/")


def authenticate_credentials(
    session: Session,
    username: str,
    password: str,
) -> User | None:
    """Look up user by username and verify Argon2 password hash."""
    user = session.exec(select(User).where(User.username == username.strip())).first()
    if user is None or not user.active:
        return None
    if not verify_password(user.password_hash, password):
        return None
    return user


def resolve_user_from_request(
    request: Request,
    settings: UXSettings,
) -> AuthenticatedUser | None:
    """Decode and validate JWT from cookie, enforcing the 30-min idle timeout."""
    token = request.cookies.get(settings.cookie_name)
    if not token:
        return None
    try:
        decoded = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None

    now = int(time.time())
    last_act = int(decoded.get("last_activity", 0))
    if now - last_act > settings.idle_timeout_sec:
        return None

    return AuthenticatedUser(
        username=str(decoded["sub"]),
        role=str(decoded["role"]),
        state_code=decoded.get("state_code"),
        state_name=decoded.get("state_name"),
        display_name=str(decoded.get("display_name", decoded["sub"])),
        designation=str(decoded.get("designation", "")),
    )


def require_authenticated(
    request: Request,
    settings: UXSettings,
    *,
    forbidden_on_anon: bool = True,
) -> AuthenticatedUser:
    """Require any signed-in officer; raises HTTP 403/401 when unauthenticated."""
    principal = resolve_user_from_request(request, settings)
    if principal is None:
        code = status.HTTP_403_FORBIDDEN if forbidden_on_anon else status.HTTP_401_UNAUTHORIZED
        raise HTTPException(status_code=code, detail="Authentication required")
    return principal


def require_central_officer(request: Request, settings: UXSettings) -> AuthenticatedUser:
    """Require Central MHI/ICAT officer role; raises 403 for public and state officers."""
    principal = require_authenticated(request, settings, forbidden_on_anon=True)
    if principal.role != ROLE_CENTRAL:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Central officer privileges required",
        )
    return principal


def require_state_officer(
    request: Request,
    settings: UXSettings,
    state_code: str,
) -> AuthenticatedUser:
    """Require State Nodal Officer bound strictly to `state_code`."""
    principal = require_authenticated(request, settings, forbidden_on_anon=True)
    if principal.role != ROLE_STATE or (principal.state_code or "").upper() != state_code.upper():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Write/workspace access restricted to State Nodal Officer for {state_code}",
        )
    return principal
