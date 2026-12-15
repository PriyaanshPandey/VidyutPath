"""Create core layer tables, spatial GIST indexes, btree indexes, and GIN trigram indexes.

Revision ID: 0004_core_layer
Revises: 0003_staging_layer
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0004_core_layer"
down_revision: str | Sequence[str] | None = "0003_staging_layer"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.states (
            state_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            code TEXT NOT NULL UNIQUE,
            geom geometry(MultiPolygon, 4326) NOT NULL
        );
        CREATE INDEX IF NOT EXISTS ix_core_states_geom
            ON core.states USING GIST (geom);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.districts (
            district_id TEXT PRIMARY KEY,
            state_id TEXT NOT NULL REFERENCES core.states(state_id),
            name TEXT NOT NULL,
            geom geometry(MultiPolygon, 4326) NOT NULL
        );
        CREATE INDEX IF NOT EXISTS ix_core_districts_geom
            ON core.districts USING GIST (geom);
        CREATE INDEX IF NOT EXISTS ix_core_districts_state_id
            ON core.districts (state_id);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.name_aliases (
            id BIGSERIAL PRIMARY KEY,
            entity_type TEXT NOT NULL CHECK (entity_type IN ('state', 'district')),
            alias_text_normalised TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            source TEXT NOT NULL,
            CONSTRAINT uq_core_name_aliases UNIQUE (entity_type, alias_text_normalised, source)
        );
        CREATE INDEX IF NOT EXISTS ix_core_name_aliases_lookup
            ON core.name_aliases (entity_type, alias_text_normalised);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.operators (
            operator_id TEXT PRIMARY KEY,
            name_canonical TEXT NOT NULL UNIQUE,
            ownership TEXT NOT NULL DEFAULT 'unknown'
                CHECK (ownership IN ('govt', 'private', 'unknown'))
        );
        CREATE INDEX IF NOT EXISTS ix_core_operators_name_trgm
            ON core.operators USING GIN (name_canonical gin_trgm_ops);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.stations (
            station_id TEXT PRIMARY KEY,
            operator_id TEXT REFERENCES core.operators(operator_id),
            name TEXT NOT NULL,
            name_normalised TEXT GENERATED ALWAYS AS (lower(btrim(name))) STORED,
            address_text TEXT,
            city_village TEXT,
            state_id TEXT REFERENCES core.states(state_id),
            district_id TEXT REFERENCES core.districts(district_id),
            geom geography(Point, 4326) NOT NULL,
            source TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'potentially_inactive', 'inactive', 'completed_new')),
            first_seen TIMESTAMPTZ NOT NULL DEFAULT now(),
            last_seen TIMESTAMPTZ NOT NULL DEFAULT now(),
            missed_refreshes INTEGER NOT NULL DEFAULT 0,
            geocode_quality TEXT NOT NULL DEFAULT 'unknown'
        );
        CREATE INDEX IF NOT EXISTS ix_core_stations_geom
            ON core.stations USING GIST (geom);
        CREATE INDEX IF NOT EXISTS ix_core_stations_state_id
            ON core.stations (state_id);
        CREATE INDEX IF NOT EXISTS ix_core_stations_district_id
            ON core.stations (district_id);
        CREATE INDEX IF NOT EXISTS ix_core_stations_status
            ON core.stations (status);
        CREATE INDEX IF NOT EXISTS ix_core_stations_name_trgm
            ON core.stations USING GIN (name_normalised gin_trgm_ops);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.charger_units (
            unit_id TEXT PRIMARY KEY,
            station_id TEXT NOT NULL REFERENCES core.stations(station_id) ON DELETE CASCADE,
            connector_type TEXT,
            charger_rating_kw DOUBLE PRECISION,
            connector_rating_kw DOUBLE PRECISION,
            connector_count INTEGER NOT NULL DEFAULT 1,
            raw_text_charger_type TEXT,
            raw_text_rating TEXT
        );
        CREATE INDEX IF NOT EXISTS ix_core_charger_units_station_id
            ON core.charger_units (station_id);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.station_source_links (
            station_id TEXT NOT NULL REFERENCES core.stations(station_id) ON DELETE CASCADE,
            source TEXT NOT NULL,
            source_record_ref TEXT NOT NULL,
            first_seen TIMESTAMPTZ NOT NULL DEFAULT now(),
            last_seen TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (station_id, source, source_record_ref)
        );
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.rto (
            rto_id TEXT PRIMARY KEY,
            state_id TEXT NOT NULL REFERENCES core.states(state_id),
            rto_code TEXT NOT NULL,
            rto_name TEXT NOT NULL,
            district_id TEXT NULL REFERENCES core.districts(district_id),
            mapping_confidence TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS ix_core_rto_state_id ON core.rto (state_id);
        CREATE INDEX IF NOT EXISTS ix_core_rto_district_id ON core.rto (district_id);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.ev_registrations_yearly (
            rto_id TEXT NOT NULL REFERENCES core.rto(rto_id),
            year INTEGER NOT NULL,
            bov_count INTEGER NOT NULL CHECK (bov_count >= 0),
            as_of_date DATE NOT NULL,
            PRIMARY KEY (rto_id, year, as_of_date)
        );
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.ev_registrations_by_category (
            rto_id TEXT NOT NULL REFERENCES core.rto(rto_id),
            category TEXT NOT NULL CHECK (category IN ('2W', '3W', '4W', 'BUS', 'OTHER')),
            count INTEGER NOT NULL CHECK (count >= 0),
            as_of_date DATE NOT NULL,
            PRIMARY KEY (rto_id, category, as_of_date)
        );
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.vehicle_class_map (
            vehicle_class_code TEXT PRIMARY KEY,
            category TEXT NOT NULL CHECK (category IN ('2W', '3W', '4W', 'BUS', 'OTHER')),
            description TEXT NOT NULL,
            verified BOOLEAN NOT NULL DEFAULT false
        );
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.ev_registrations_state_class (
            state_id TEXT NOT NULL REFERENCES core.states(state_id),
            vehicle_class_code TEXT NOT NULL REFERENCES core.vehicle_class_map(vehicle_class_code),
            count INTEGER NOT NULL CHECK (count >= 0),
            as_of_date DATE NOT NULL,
            PRIMARY KEY (state_id, vehicle_class_code, as_of_date)
        );
        CREATE INDEX IF NOT EXISTS ix_core_ev_reg_state_class_state_id
            ON core.ev_registrations_state_class (state_id);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.candidate_sites (
            candidate_id TEXT PRIMARY KEY,
            geom geometry(Point, 4326) NOT NULL,
            poi_type TEXT NOT NULL,
            state_id TEXT REFERENCES core.states(state_id),
            district_id TEXT REFERENCES core.districts(district_id),
            grid_dist_m DOUBLE PRECISION,
            spare_kw DOUBLE PRECISION,
            pop_density_km2 DOUBLE PRECISION,
            ntl_radiance DOUBLE PRECISION,
            nearest_toll_km DOUBLE PRECISION,
            traffic_proxy DOUBLE PRECISION,
            region_multiplier DOUBLE PRECISION
        );
        CREATE INDEX IF NOT EXISTS ix_core_candidate_sites_geom
            ON core.candidate_sites USING GIST (geom);
        CREATE INDEX IF NOT EXISTS ix_core_candidate_sites_state_id
            ON core.candidate_sites (state_id);
        CREATE INDEX IF NOT EXISTS ix_core_candidate_sites_district_id
            ON core.candidate_sites (district_id);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.grid_assets (
            asset_id TEXT PRIMARY KEY,
            asset_type TEXT NOT NULL,
            geom geometry(Point, 4326) NOT NULL,
            name TEXT,
            voltage_kv DOUBLE PRECISION NULL
        );
        CREATE INDEX IF NOT EXISTS ix_core_grid_assets_geom
            ON core.grid_assets USING GIST (geom);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.toll_plazas (
            plaza_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            geom geometry(Point, 4326) NOT NULL
        );
        CREATE INDEX IF NOT EXISTS ix_core_toll_plazas_geom
            ON core.toll_plazas USING GIST (geom);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.toll_traffic_monthly (
            plaza_id TEXT NOT NULL REFERENCES core.toll_plazas(plaza_id),
            month DATE NOT NULL,
            pcu DOUBLE PRECISION NOT NULL,
            PRIMARY KEY (plaza_id, month)
        );
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.forecast_state (
            state_id TEXT NOT NULL REFERENCES core.states(state_id),
            year INTEGER NOT NULL,
            scenario TEXT NOT NULL,
            value DOUBLE PRECISION NOT NULL,
            lo80 DOUBLE PRECISION,
            hi80 DOUBLE PRECISION,
            lo95 DOUBLE PRECISION,
            hi95 DOUBLE PRECISION,
            PRIMARY KEY (state_id, year, scenario)
        );
        CREATE INDEX IF NOT EXISTS ix_core_forecast_state_state_id
            ON core.forecast_state (state_id);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.data_quality_runs (
            run_id UUID PRIMARY KEY,
            run_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            report JSONB NOT NULL
        );
        """
    )


def downgrade() -> None:
    for tbl in (
        "data_quality_runs",
        "forecast_state",
        "toll_traffic_monthly",
        "toll_plazas",
        "grid_assets",
        "candidate_sites",
        "ev_registrations_state_class",
        "vehicle_class_map",
        "ev_registrations_by_category",
        "ev_registrations_yearly",
        "rto",
        "station_source_links",
        "charger_units",
        "stations",
        "operators",
        "name_aliases",
        "districts",
        "states",
    ):
        op.execute(f"DROP TABLE IF EXISTS core.{tbl} CASCADE;")
