"""Phase 0 smoke test verifying PostgreSQL 16 + PostGIS connection, extensions, and schemas."""

from __future__ import annotations

from sqlalchemy import text

from db.connection import get_engine


def test_postgis_version_and_schemas() -> None:
    engine = get_engine()
    with engine.connect() as conn:
        postgis_ver = conn.execute(text("SELECT PostGIS_Version();")).scalar_one()
        assert postgis_ver and isinstance(postgis_ver, str)

        exts = {
            row[0]
            for row in conn.execute(
                text("SELECT extname FROM pg_extension WHERE extname IN ('postgis', 'pg_trgm');")
            ).fetchall()
        }
        assert exts == {"postgis", "pg_trgm"}

        schemas = {
            row[0]
            for row in conn.execute(
                text(
                    "SELECT schema_name FROM information_schema.schemata "
                    "WHERE schema_name IN ('raw', 'staging', 'core', 'app');"
                )
            ).fetchall()
        }
        assert schemas == {"raw", "staging", "core", "app"}
