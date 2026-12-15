"""Unified ASGI FastAPI entrypoint exposing Phase 7 DB/auth routes and `/v1/...` analytics routes."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI

from evplan.api.app import create_app as _create_evplan_app


def create_app(*, root_dir: Path | None = None, tier: str = "REAL") -> FastAPI:
    """Create the URJA-X FastAPI application with OpenAPI `/docs`, auth/RLS workflow, and `/v1/` routes."""
    return _create_evplan_app(root_dir=root_dir, tier=tier)


app = create_app(tier="REAL")
