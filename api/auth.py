"""Password hashing (bcrypt) and JWT access/refresh token utilities."""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import bcrypt
import jwt
from dotenv import load_dotenv
from fastapi import HTTPException, status

REPO_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(REPO_ROOT / ".env", override=False)

JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_MINUTES = 60
REFRESH_TOKEN_DAYS = 7


@dataclass(frozen=True)
class AuthUser:
    user_id: str
    email: str
    role: Literal["state", "mhi", "admin"]
    state_id: str | None
    full_name: str | None = None


def _get_jwt_secret() -> str:
    secret = os.environ.get("JWT_SECRET", "").strip()
    if not secret:
        # Local dev fallback only if .env lacks JWT_SECRET
        return "dev_jwt_secret_change_me_in_prod"
    return secret


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt."""
    if not password:
        raise ValueError("Password must not be empty")
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    if not password or not password_hash:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def _issue_token(
    user: AuthUser,
    *,
    token_type: Literal["access", "refresh"],
    expires_delta: timedelta,
) -> str:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": user.user_id,
        "email": user.email,
        "role": user.role,
        "state_id": user.state_id,
        "token_type": token_type,
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    return jwt.encode(payload, _get_jwt_secret(), algorithm=JWT_ALGORITHM)


def create_access_token(
    user: AuthUser,
    *,
    minutes: int = ACCESS_TOKEN_MINUTES,
) -> str:
    """Issue a short-lived JWT access token."""
    return _issue_token(user, token_type="access", expires_delta=timedelta(minutes=minutes))


def create_refresh_token(
    user: AuthUser,
    *,
    days: int = REFRESH_TOKEN_DAYS,
) -> str:
    """Issue a long-lived JWT refresh token."""
    return _issue_token(user, token_type="refresh", expires_delta=timedelta(days=days))


def decode_token(token: str, *, expected_type: Literal["access", "refresh"]) -> dict[str, Any]:
    """Decode and validate a JWT access or refresh token."""
    try:
        payload = jwt.decode(token, _get_jwt_secret(), algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired",
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
        ) from exc

    if payload.get("token_type") != expected_type:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Expected {expected_type} token",
        )
    if not payload.get("sub") or payload.get("role") not in {"state", "mhi", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed token claims",
        )
    return dict(payload)
