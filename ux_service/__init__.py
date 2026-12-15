"""Additive Control Room, Auth, Proposal Workflow, and Site Tracking API layer for Urja-X / VidyutPath.

Strictly imports `evplan` read-only (`evplan/` stays completely frozen).
"""

from ux_service.app import app, create_ux_app

__all__ = ["app", "create_ux_app"]
