"""Phase 1 schema verification tests: tables, GIST/btree/trigram indexes, and vehicle_class_map seed."""

from __future__ import annotations

from sqlalchemy import text

from db.connection import get_engine
from db.seeds.seed_vehicle_class_map import VEHICLE_CLASS_GUESSES, seed_vehicle_class_map

EXPECTED_TABLES: dict[str, set[str]] = {
    "raw": {
        "ingest_batches",
        "chargers_csv",
        "vahan_rto_yearly",
        "vahan_rto_master",
        "vahan_state_class",
        "vahan_rto_district_map",
        "ihmcl_traffic",
        "fuel_pumps",
        "electricity_points",
        "forecast_state",
    },
    "staging": {
        "quarantine",
        "chargers",
        "vahan_rto_yearly",
        "vahan_rto_master",
        "vahan_state_class",
        "vahan_rto_district_map",
        "ihmcl_traffic",
        "fuel_pumps",
        "grid_assets",
        "forecast_state",
    },
    "core": {
        "states",
        "districts",
        "name_aliases",
        "operators",
        "stations",
        "charger_units",
        "station_source_links",
        "rto",
        "ev_registrations_yearly",
        "ev_registrations_by_category",
        "vehicle_class_map",
        "ev_registrations_state_class",
        "candidate_sites",
        "grid_assets",
        "toll_plazas",
        "toll_traffic_monthly",
        "forecast_state",
        "data_quality_runs",
    },
    "app": {
        "users",
        "proposals",
        "budget_pools",
        "allocations",
        "sites",
        "dprs",
        "jobs",
        "audit_log",
    },
}


def test_all_phase1_tables_exist() -> None:
    engine = get_engine()
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT table_schema, table_name "
                "FROM information_schema.tables "
                "WHERE table_schema IN ('raw', 'staging', 'core', 'app') "
                "AND table_type = 'BASE TABLE';"
            )
        ).fetchall()
    found: dict[str, set[str]] = {s: set() for s in EXPECTED_TABLES}
    for schema, table in rows:
        found.setdefault(schema, set()).add(table)
    for schema, expected in EXPECTED_TABLES.items():
        missing = expected - found[schema]
        assert not missing, f"Missing tables in {schema}: {sorted(missing)}"


def test_every_geom_column_has_gist_index() -> None:
    engine = get_engine()
    with engine.connect() as conn:
        geom_cols = conn.execute(
            text(
                """
                SELECT n.nspname, c.relname, a.attname
                FROM pg_attribute a
                JOIN pg_class c ON a.attrelid = c.oid
                JOIN pg_namespace n ON c.relnamespace = n.oid
                JOIN pg_type t ON a.atttypid = t.oid
                WHERE n.nspname IN ('raw', 'staging', 'core', 'app')
                  AND c.relkind = 'r'
                  AND a.attnum > 0
                  AND NOT a.attisdropped
                  AND t.typname IN ('geometry', 'geography');
                """
            )
        ).fetchall()
        assert geom_cols, "Expected spatial geometry/geography columns"

        gist_indexed = {
            (row[0], row[1], row[2])
            for row in conn.execute(
                text(
                    """
                    SELECT n.nspname, tbl.relname, a.attname
                    FROM pg_index ix
                    JOIN pg_class idx ON ix.indexrelid = idx.oid
                    JOIN pg_class tbl ON ix.indrelid = tbl.oid
                    JOIN pg_namespace n ON tbl.relnamespace = n.oid
                    JOIN pg_am am ON idx.relam = am.oid
                    JOIN pg_attribute a ON a.attrelid = tbl.oid AND a.attnum = ANY(ix.indkey)
                    WHERE am.amname = 'gist'
                      AND n.nspname IN ('raw', 'staging', 'core', 'app');
                    """
                )
            ).fetchall()
        }
    missing_gist = [col for col in geom_cols if tuple(col) not in gist_indexed]
    assert not missing_gist, f"Spatial columns missing GIST index: {missing_gist}"


def test_btree_and_trigram_indexes_exist() -> None:
    engine = get_engine()
    with engine.connect() as conn:
        trgm_indexed = {
            (row[0], row[1], row[2])
            for row in conn.execute(
                text(
                    """
                    SELECT n.nspname, tbl.relname, a.attname
                    FROM pg_index ix
                    JOIN pg_class idx ON ix.indexrelid = idx.oid
                    JOIN pg_class tbl ON ix.indrelid = tbl.oid
                    JOIN pg_namespace n ON tbl.relnamespace = n.oid
                    JOIN pg_am am ON idx.relam = am.oid
                    JOIN pg_attribute a ON a.attrelid = tbl.oid AND a.attnum = ANY(ix.indkey)
                    WHERE am.amname = 'gin'
                      AND n.nspname = 'core';
                    """
                )
            ).fetchall()
        }
        assert ("core", "stations", "name_normalised") in trgm_indexed
        assert ("core", "operators", "name_canonical") in trgm_indexed

        btree_cols = {
            (row[0], row[1], row[2])
            for row in conn.execute(
                text(
                    """
                    SELECT n.nspname, tbl.relname, a.attname
                    FROM pg_index ix
                    JOIN pg_class idx ON ix.indexrelid = idx.oid
                    JOIN pg_class tbl ON ix.indrelid = tbl.oid
                    JOIN pg_namespace n ON tbl.relnamespace = n.oid
                    JOIN pg_am am ON idx.relam = am.oid
                    JOIN pg_attribute a ON a.attrelid = tbl.oid AND a.attnum = ANY(ix.indkey)
                    WHERE am.amname = 'btree'
                      AND n.nspname IN ('staging', 'core', 'app')
                      AND a.attname IN ('state_id', 'district_id', 'status');
                    """
                )
            ).fetchall()
        }
        for target in [
            ("core", "districts", "state_id"),
            ("core", "stations", "state_id"),
            ("core", "stations", "district_id"),
            ("core", "stations", "status"),
            ("core", "rto", "state_id"),
            ("core", "rto", "district_id"),
            ("core", "candidate_sites", "state_id"),
            ("core", "candidate_sites", "district_id"),
            ("app", "proposals", "state_id"),
            ("app", "proposals", "status"),
            ("app", "sites", "state_id"),
            ("app", "sites", "status"),
            ("app", "jobs", "status"),
        ]:
            assert target in btree_cols, f"Missing btree index on {target}"


def test_seed_vehicle_class_map_idempotent() -> None:
    engine = get_engine()
    n1 = seed_vehicle_class_map(engine)
    n2 = seed_vehicle_class_map(engine)
    assert n1 == n2 == len(VEHICLE_CLASS_GUESSES) == 19

    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT vehicle_class_code, category, verified "
                "FROM core.vehicle_class_map ORDER BY vehicle_class_code;"
            )
        ).fetchall()
    assert len(rows) == 19
    assert all(row[2] is False for row in rows)
