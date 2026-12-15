"""Phase 3 tests: charger parsing, coordinate swap, validation/quarantine, H3 dedupe, idempotency, and delta updates."""

from __future__ import annotations

import csv
from pathlib import Path

from sqlalchemy import text

from db.connection import get_engine
from pipeline.dedupe.chargers import deterministic_station_id, haversine_m
from pipeline.run import run_chargers_pipeline
from pipeline.transform.chargers import (
    canonicalise_operator,
    map_ownership,
    parse_connector_count,
    parse_connector_type,
    parse_coordinates,
    parse_rating_kw,
)

CSV_HEADERS = [
    "CPO Name",
    "Govt/Private",
    "State",
    "District",
    "City/Village",
    "Location",
    "Latitude",
    "Longitude",
    "Types of Chargers Installed/ Connector",
    "Charger Rating",
    "Connector Rating",
    "No. of Connector",
]


def _write_csv(path: Path, rows: list[list[str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(CSV_HEADERS)
        w.writerows(rows)


def _cleanup_source(source_name: str) -> None:
    eng = get_engine()
    with eng.begin() as conn:
        conn.execute(
            text("DELETE FROM core.station_source_links WHERE source = :src;"),
            {"src": source_name},
        )
        conn.execute(
            text("DELETE FROM core.charger_units WHERE source = :src;"),
            {"src": source_name},
        )
        conn.execute(
            text("DELETE FROM core.stations WHERE source = :src;"),
            {"src": source_name},
        )
        conn.execute(
            text("DELETE FROM staging.quarantine WHERE source_name = :src;"),
            {"src": source_name},
        )
        conn.execute(
            text(
                "DELETE FROM staging.dedupe_audit "
                "WHERE batch_id IN (SELECT batch_id FROM raw.ingest_batches WHERE source_name = :src);"
            ),
            {"src": source_name},
        )
        conn.execute(
            text("DELETE FROM staging.stations_clean WHERE source_name = :src;"),
            {"src": source_name},
        )
        conn.execute(
            text(
                "DELETE FROM core.pipeline_runs "
                "WHERE batch_id IN (SELECT batch_id FROM raw.ingest_batches WHERE source_name = :src);"
            ),
            {"src": source_name},
        )
        conn.execute(
            text(
                "DELETE FROM raw.chargers_csv "
                "WHERE batch_id IN (SELECT batch_id FROM raw.ingest_batches WHERE source_name = :src);"
            ),
            {"src": source_name},
        )
        conn.execute(
            text("DELETE FROM raw.ingest_batches WHERE source_name = :src;"),
            {"src": source_name},
        )


def test_parsing_rules() -> None:
    assert parse_connector_type("LEV AC Charge point") == ("LEV_AC", None)
    assert parse_connector_type("Bharat AC-001") == ("BHARAT_AC_001", None)
    assert parse_connector_type("CCS-II") == ("CCS2", None)
    assert parse_connector_type("Type-II AC") == ("TYPE2", None)
    assert parse_connector_type("Combo (CCS-II + CHAdeMo + Type II)") == (
        "COMBO_CCS2_CHADEMO_TYPE2",
        None,
    )
    assert parse_connector_type("UnknownPlug99") == (None, "unmapped_connector_type")

    assert parse_rating_kw("60", field_label="charger_rating") == (60.0, None)
    assert parse_rating_kw("7.4 kW", field_label="charger_rating") == (7.4, None)
    assert parse_rating_kw("3300 W", field_label="charger_rating") == (3.3, None)
    assert parse_rating_kw("60+60+22", field_label="connector_rating") == (
        None,
        "multi_valued_connector_rating",
    )

    assert parse_connector_count("3") == (3, None)
    assert parse_connector_count("abc") == (None, "unparseable_connector_count")

    # Swapped coordinates fixed unambiguously
    lat, lon, swp, qual, note = parse_coordinates("77.59460", "12.97160")
    assert (lat, lon, swp, qual, note) == (12.9716, 77.5946, True, "high", "swapped_lat_lon_fixed")

    # Corrupted coordinates
    assert parse_coordinates("27.6847", "27.6847")[4] == "lat_equals_lon"
    assert parse_coordinates("27.3092", "###########")[4] == "non_numeric_coords"
    assert parse_coordinates("0", "77.20")[4] == "zero_coords"

    # Operator canonicalisation & ownership
    oid1, oname1 = canonicalise_operator("CORPORAT ION OF CHENNAI")
    oid2, oname2 = canonicalise_operator("Corporation of Chennai Pvt. Ltd.")
    assert oname1 == "Corporation Of Chennai"
    assert oid1 == oid2
    assert map_ownership("Govt.") == "govt"
    assert map_ownership("Private") == "private"
    assert map_ownership("") == "unknown"

    # Deterministic station_id
    s1 = deterministic_station_id(12.97160, 77.59460, "Tata Power")
    s2 = deterministic_station_id(12.971604, 77.594599, "tata power")
    assert s1 == s2


def test_synthetic_dedupe_validation_idempotency_and_delta(tmp_path: Path) -> None:
    src = "test_synth_chargers_p3"
    _cleanup_source(src)
    try:
        # Base rows:
        # 1 & 2: Near-duplicate (~12m apart, same operator Tata Power, similar location) -> MERGE into 1 station with 2 distinct units
        # 3: Exact same location as row 1, DIFFERENT operator (Ather) -> MUST NOT merge!
        # 4: Same operator Tata Power, ~150m away -> MUST NOT merge!
        # 5: Swapped lat/lon (77.20900, 28.61390) in Delhi, missing district -> warning (not quarantined!)
        # 6: Spatial fallback: blank state, valid Karnataka point (12.9716, 77.5946) -> resolved via ST_Contains
        # 7: State polygon mismatch (Delhi coords labeled Maharashtra) -> QUARANTINE
        # 8: Out-of-India coords (lat == lon) -> QUARANTINE
        # 9: Missing operator -> QUARANTINE
        # 10: Rating > 1000 kW -> QUARANTINE
        # 11: Connector count <= 0 -> QUARANTINE
        v1_rows = [
            [
                "Tata Power",
                "Private",
                "Karnataka",
                "Bengaluru Urban",
                "Bengaluru",
                "MG Road Metro Mall",
                "12.97560",
                "77.60660",
                "CCS-II",
                "60",
                "60",
                "1",
            ],
            [
                "Tata Power Pvt Ltd",
                "Private",
                "Karnataka",
                "Bengaluru Urban",
                "Bengaluru",
                "MG Road Metro Mall Gate 2",
                "12.97570",
                "77.60665",
                "Type-II AC",
                "7.4",
                "7.4",
                "2",
            ],
            [
                "Ather",
                "Private",
                "Karnataka",
                "Bengaluru Urban",
                "Bengaluru",
                "MG Road Metro Mall",
                "12.97560",
                "77.60660",
                "LEV AC Charge point",
                "3.3",
                "3.3",
                "1",
            ],
            [
                "Tata Power",
                "Private",
                "Karnataka",
                "Bengaluru Urban",
                "Bengaluru",
                "Brigade Road",
                "12.97400",
                "77.60750",
                "CCS-II",
                "30",
                "30",
                "1",
            ],
            [
                "EESL",
                "Govt.",
                "Delhi",
                "",
                "",
                "",
                "77.20900",
                "28.61390",
                "Bharat AC-001",
                "10",
                "3.3",
                "3",
            ],
            [
                "BESCOM",
                "Govt.",
                "",
                "Bengaluru Urban",
                "Bengaluru",
                "Cubbon Park",
                "12.97160",
                "77.59460",
                "Bharat DC-001",
                "15",
                "15",
                "1",
            ],
            [
                "IOCL",
                "Govt.",
                "Maharashtra",
                "Pune",
                "Pune",
                "Wrong State Coords",
                "28.61390",
                "77.20900",
                "CCS-II",
                "30",
                "30",
                "1",
            ],
            [
                "IOCL",
                "Govt.",
                "Bihar",
                "Patna",
                "Patna",
                "Bad Coords",
                "25.59410",
                "25.59410",
                "CCS-II",
                "30",
                "30",
                "1",
            ],
            [
                "",
                "Private",
                "Delhi",
                "New Delhi",
                "Delhi",
                "No Operator",
                "28.62000",
                "77.21000",
                "CCS-II",
                "30",
                "30",
                "1",
            ],
            [
                "HPCL",
                "Govt.",
                "Delhi",
                "New Delhi",
                "Delhi",
                "Over 1000 kW",
                "28.62500",
                "77.21500",
                "CCS-II",
                "1500",
                "1500",
                "1",
            ],
            [
                "BPCL",
                "Govt.",
                "Delhi",
                "New Delhi",
                "Delhi",
                "Zero connectors",
                "28.63000",
                "77.22000",
                "CCS-II",
                "30",
                "30",
                "0",
            ],
        ]
        assert haversine_m(12.97560, 77.60660, 12.97570, 77.60665) < 50.0
        assert haversine_m(12.97560, 77.60660, 12.97400, 77.60750) > 50.0

        f_v1 = tmp_path / "chargers_v1.csv"
        _write_csv(f_v1, v1_rows)

        s1 = run_chargers_pipeline(f_v1, source_name=src)
        assert s1.skipped is False
        assert s1.raw_rows_in == 11
        assert s1.quarantined_rows == 5
        assert s1.quarantine_by_reason == {
            "STATE_POLYGON_MISMATCH": 1,
            "COORDS_LAT_EQUALS_LON": 1,
            "MISSING_OPERATOR": 1,
            "INVALID_CHARGER_RATING": 1,
            "INVALID_CONNECTOR_COUNT": 1,
        }
        assert s1.stations_before_dedupe == 6
        assert s1.stations_after_dedupe == 5  # rows 1+2 merged; 3, 4, 5, 6 separate
        assert s1.merges_count == 1
        assert s1.charger_units_total == 6  # merged station keeps both CCS-II and Type-II AC

        eng = get_engine()
        with eng.connect() as conn:
            st_cnt_1 = conn.execute(
                text("SELECT COUNT(*) FROM core.stations WHERE source = :src;"),
                {"src": src},
            ).scalar_one()
            un_cnt_1 = conn.execute(
                text("SELECT COUNT(*) FROM core.charger_units WHERE source = :src;"),
                {"src": src},
            ).scalar_one()
            audit_cnt = conn.execute(
                text("SELECT COUNT(*) FROM staging.dedupe_audit WHERE batch_id = :bid;"),
                {"bid": str(s1.batch_id)},
            ).scalar_one()
            # Verify ST_DWithin in PostGIS matches
            nearby_cnt = conn.execute(
                text(
                    "SELECT COUNT(*) FROM core.stations "
                    "WHERE source = :src "
                    "AND ST_DWithin(geom, ST_SetSRID(ST_MakePoint(77.60660, 12.97560), 4326)::geography, 50);"
                ),
                {"src": src},
            ).scalar_one()
        assert st_cnt_1 == 5
        assert un_cnt_1 == 6
        assert audit_cnt == 1
        assert nearby_cnt == 2  # Tata Power merged station + Ather station (not merged!)

        # Idempotent re-run of exact same file -> skipped=True, counts identical
        s1_again = run_chargers_pipeline(f_v1, source_name=src)
        assert s1_again.skipped is True
        with eng.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT COUNT(*) FROM core.stations WHERE source = :src;"),
                    {"src": src},
                ).scalar_one()
                == 5
            )
            assert (
                conn.execute(
                    text("SELECT COUNT(*) FROM core.charger_units WHERE source = :src;"),
                    {"src": src},
                ).scalar_one()
                == 6
            )

        # Modified file: 3 rows changed (row 3 rating 3.3->7.4, row 4 rating 30->60, row 5 rating 10->22),
        # 2 rows added (new stations), 1 row removed (row 6 BESCOM removed)
        v2_rows = [
            v1_rows[0],
            v1_rows[1],
            [
                "Ather",
                "Private",
                "Karnataka",
                "Bengaluru Urban",
                "Bengaluru",
                "MG Road Metro Mall",
                "12.97560",
                "77.60660",
                "Type-II AC",
                "7.4",
                "7.4",
                "2",
            ],
            [
                "Tata Power",
                "Private",
                "Karnataka",
                "Bengaluru Urban",
                "Bengaluru",
                "Brigade Road",
                "12.97400",
                "77.60750",
                "CCS-II",
                "60",
                "60",
                "2",
            ],
            [
                "EESL",
                "Govt.",
                "Delhi",
                "",
                "",
                "",
                "77.20900",
                "28.61390",
                "Type-II AC",
                "22",
                "22",
                "1",
            ],
            # Row 6 removed!
            v1_rows[6],
            v1_rows[7],
            v1_rows[8],
            v1_rows[9],
            v1_rows[10],
            # 2 added stations
            [
                "Zeon Charging",
                "Private",
                "Tamil Nadu",
                "Chennai",
                "Chennai",
                "Anna Nagar Plaza",
                "13.08500",
                "80.21000",
                "CCS-II",
                "60",
                "60",
                "2",
            ],
            [
                "Reliance BP",
                "Private",
                "Maharashtra",
                "Mumbai",
                "Mumbai",
                "Bandra Hub",
                "19.06000",
                "72.83500",
                "CCS-II",
                "120",
                "120",
                "2",
            ],
        ]
        f_v2 = tmp_path / "chargers_v2.csv"
        _write_csv(f_v2, v2_rows)

        s2 = run_chargers_pipeline(f_v2, source_name=src)
        assert s2.skipped is False
        assert s2.stations_after_dedupe == 6  # 4 kept/updated + 2 new
        assert (
            s2.stations_marked_missing == 1
        )  # removed BESCOM station missed_refreshes incremented

        with eng.connect() as conn:
            statuses: dict[str, int] = {
                str(r[0]): int(r[1])
                for r in conn.execute(
                    text(
                        "SELECT status, COUNT(*) FROM core.stations WHERE source = :src GROUP BY status;"
                    ),
                    {"src": src},
                ).fetchall()
            }
            # Phase 6 rule: stays 'active' until 3 misses -> 'potentially_inactive'
            assert statuses == {"active": 7}

            # Verify removed BESCOM station has missed_refreshes = 1
            bescom_sid = deterministic_station_id(12.97160, 77.59460, "BESCOM")
            missed = conn.execute(
                text("SELECT missed_refreshes FROM core.stations WHERE station_id = :sid;"),
                {"sid": bescom_sid},
            ).scalar_one()
            assert missed == 1

            # Verify Ather's unit was replaced with 7.4 kW Type-II AC (not duplicated with old 3.3 kW)
            ather_sid = deterministic_station_id(12.97560, 77.60660, "Ather")
            ather_units = conn.execute(
                text(
                    "SELECT connector_type, charger_rating_kw FROM core.charger_units "
                    "WHERE station_id = :sid AND source = :src;"
                ),
                {"sid": ather_sid, "src": src},
            ).fetchall()
            assert ather_units == [("TYPE2", 7.4)]
    finally:
        _cleanup_source(src)


def test_real_chargers_loaded_in_core() -> None:
    eng = get_engine()
    with eng.connect() as conn:
        st_cnt = conn.execute(
            text("SELECT COUNT(*) FROM core.stations WHERE source = 'chargers_csv';")
        ).scalar_one()
        un_cnt = conn.execute(
            text("SELECT COUNT(*) FROM core.charger_units WHERE source = 'chargers_csv';")
        ).scalar_one()
        run_cnt = conn.execute(
            text(
                "SELECT COUNT(*) FROM core.pipeline_runs "
                "WHERE pipeline_name = 'chargers' AND status = 'completed';"
            )
        ).scalar_one()
    assert st_cnt > 25_000
    assert un_cnt > 25_000
    assert run_cnt >= 1
