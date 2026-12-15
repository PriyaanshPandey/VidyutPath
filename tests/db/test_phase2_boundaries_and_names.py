"""Phase 2 tests: boundaries, name normaliser, 30+ tricky state/district resolvers, spatial fallback, and review CSV."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import text

from db.connection import get_engine
from pipeline.load.boundaries import DEFAULT_REFERENCE_DIR, DEFAULT_REVIEW_CSV
from pipeline.transform.admin_resolver import (
    resolve_district,
    resolve_state,
    resolve_state_from_point,
)
from pipeline.transform.name_normaliser import normalise_name


def test_boundaries_loaded_and_valid() -> None:
    engine = get_engine()
    with engine.connect() as conn:
        st_count = conn.execute(text("SELECT COUNT(*) FROM core.states;")).scalar_one()
        dt_count = conn.execute(text("SELECT COUNT(*) FROM core.districts;")).scalar_one()
        bad_st = conn.execute(
            text(
                "SELECT COUNT(*) FROM core.states "
                "WHERE NOT ST_IsValid(geom) OR ST_IsEmpty(geom) OR ST_SRID(geom) != 4326;"
            )
        ).scalar_one()
        bad_dt = conn.execute(
            text(
                "SELECT COUNT(*) FROM core.districts "
                "WHERE NOT ST_IsValid(geom) OR ST_IsEmpty(geom) OR ST_SRID(geom) != 4326;"
            )
        ).scalar_one()
        manual_aliases = conn.execute(
            text(
                "SELECT COUNT(*) FROM core.name_aliases "
                "WHERE entity_type = 'state' AND source = 'manual';"
            )
        ).scalar_one()

    assert st_count == 36
    assert dt_count == 735
    assert bad_st == 0
    assert bad_dt == 0
    assert manual_aliases >= 30
    assert (DEFAULT_REFERENCE_DIR / "india_states.geojson").exists()
    assert (DEFAULT_REFERENCE_DIR / "india_districts.geojson").exists()


def test_name_normaliser_rules() -> None:
    assert normalise_name("  Orissa  ") == "odisha"
    assert normalise_name("Uttaranchal") == "uttarakhand"
    assert normalise_name("Pondicherry") == "puducherry"
    assert normalise_name("NCT of Delhi") == "delhi"
    assert normalise_name("Mumbai District") == "mumbai"
    assert normalise_name("Dist. Pune") == "pune"
    assert normalise_name("Jammu & Kashmir") == "jammu and kashmir"
    assert normalise_name("J&K") == "jammu and kashmir"
    assert normalise_name("UT of D&NH and D&D") == "dadra and nagar haveli and daman and diu"
    assert normalise_name("Bengaluru Urban") == "bangalore urban"
    assert normalise_name("Bengaluru Urban") == normalise_name("Bangalore Urban")
    assert normalise_name("") == ""
    assert normalise_name(None) == ""


@pytest.mark.parametrize(
    ("raw_text", "expected_state_name"),
    [
        ("Odisha", "Odisha"),
        ("Orissa", "Odisha"),
        ("IN-OD", "Odisha"),
        ("Uttarakhand", "Uttarakhand"),
        ("Uttaranchal", "Uttarakhand"),
        ("Uttrakhand", "Uttarakhand"),
        ("Puducherry", "Puducherry"),
        ("Pondicherry", "Puducherry"),
        ("Delhi", "Delhi"),
        ("NCT of Delhi", "Delhi"),
        ("National Capital Territory of Delhi", "Delhi"),
        ("Dadra and Nagar Haveli and Daman and Diu", "Dadra and Nagar Haveli and Daman and Diu"),
        ("Dadra & Nagar Haveli", "Dadra and Nagar Haveli and Daman and Diu"),
        ("Daman and Diu", "Dadra and Nagar Haveli and Daman and Diu"),
        ("UT OF D&NH AND D&D", "Dadra and Nagar Haveli and Daman and Diu"),
        ("UT of DNH and DD", "Dadra and Nagar Haveli and Daman and Diu"),
        ("Jammu and Kashmir", "Jammu & Kashmir"),
        ("J&K", "Jammu & Kashmir"),
        ("Ladakh", "Ladakh"),
        ("Andaman & Nicobar Island", "Andaman & Nicobar"),
        ("A&N Islands", "Andaman & Nicobar"),
        ("Telangana", "Telangana"),
        ("TS", "Telangana"),
        ("Karnatka", "Karnataka"),  # fuzzy misspelling
        ("Maharastra", "Maharashtra"),  # fuzzy misspelling
        ("Tamilnadu", "Tamil Nadu"),
        ("Chattisgarh", "Chhattisgarh"),
    ],
)
def test_resolve_state_tricky_cases(raw_text: str, expected_state_name: str) -> None:
    engine = get_engine()
    sid, conf, method = resolve_state(raw_text, engine=engine)
    assert sid is not None, f"Failed to resolve state '{raw_text}'"
    assert conf >= 0.80
    assert method != "unmatched"
    with engine.connect() as conn:
        actual_name = conn.execute(
            text("SELECT name FROM core.states WHERE state_id = :sid;"),
            {"sid": sid},
        ).scalar_one()
    assert actual_name == expected_state_name


@pytest.mark.parametrize(
    ("state_text", "district_text", "expected_district_name"),
    [
        ("Karnataka", "Bengaluru Urban", "Bangalore"),
        ("Karnataka", "Bangalore Urban", "Bangalore"),
        ("Karnataka", "Bengaluru Rural", "Bangalore Rural"),
        ("Karnataka", "Bangalore Rural", "Bangalore Rural"),
        ("Karnataka", "Mysuru", "Mysore"),
        ("Karnataka", "Belagavi District", "Belgaum"),
        ("Karnataka", "Kalaburagi", "Gulbarga"),
        ("Haryana", "Gurugram", "Gurgaon"),
        ("Uttar Pradesh", "Prayagraj", "Allahabad"),
        ("Uttar Pradesh", "Ayodhya", "Faizabad"),
        ("Maharashtra", "Chhatrapati Sambhajinagar", "Aurangabad"),
        ("Maharashtra", "Dharashiv", "Osmanabad"),
        ("Madhya Pradesh", "Narmadapuram", "Hoshangabad"),
        ("Kerala", "Thiruvananthpuram", "Thiruvananthapuram"),  # misspelling fuzzy
        ("Kerala", "Ernakullam", "Ernakulam"),  # misspelling fuzzy
        ("Tamil Nadu", "Coimbator", "Coimbatore"),  # misspelling fuzzy
        ("Ladakh", "Leh", "Leh(Ladakh)"),
        ("Punjab", "Sri Muktsar Sahib", "Muktsar"),
        ("Bihar", "Kaimur", "Kaimur (Bhabua)"),
        ("Delhi", "New Delhi", "New Delhi"),
        ("Delhi", "South West Delhi", "South West"),
    ],
)
def test_resolve_district_tricky_cases(
    state_text: str, district_text: str, expected_district_name: str
) -> None:
    engine = get_engine()
    sid, _, _ = resolve_state(state_text, engine=engine)
    assert sid is not None
    did, conf, method = resolve_district(district_text, sid, engine=engine)
    assert did is not None, f"Failed to resolve district '{district_text}' in '{state_text}'"
    assert conf >= 0.80
    assert method != "unmatched"
    with engine.connect() as conn:
        actual_name = conn.execute(
            text("SELECT name FROM core.districts WHERE district_id = :did;"),
            {"did": did},
        ).scalar_one()
    assert actual_name == expected_district_name


def test_duplicate_district_names_disambiguated_by_state() -> None:
    engine = get_engine()
    mh_id, _, _ = resolve_state("Maharashtra", engine=engine)
    br_id, _, _ = resolve_state("Bihar", engine=engine)
    hp_id, _, _ = resolve_state("Himachal Pradesh", engine=engine)
    cg_id, _, _ = resolve_state("Chhattisgarh", engine=engine)
    assert mh_id and br_id and hp_id and cg_id

    d_mh, _, _ = resolve_district("Aurangabad", mh_id, engine=engine)
    d_br, _, _ = resolve_district("Aurangabad", br_id, engine=engine)
    assert d_mh and d_br and d_mh != d_br

    d_hp, _, _ = resolve_district("Bilaspur", hp_id, engine=engine)
    d_cg, _, _ = resolve_district("Bilaspur", cg_id, engine=engine)
    assert d_hp and d_cg and d_hp != d_cg


def test_unmatched_inputs_return_none() -> None:
    engine = get_engine()
    assert resolve_state("", engine=engine) == (None, 0.0, "empty")
    assert resolve_state("Atlantis", engine=engine) == (None, 0.0, "unmatched")
    ka_id, _, _ = resolve_state("Karnataka", engine=engine)
    assert resolve_district("Nonexistent Zilla XYZ", ka_id, engine=engine) == (
        None,
        0.0,
        "unmatched",
    )


@pytest.mark.parametrize(
    ("lat", "lon", "expected_state_name"),
    [
        (28.6139, 77.2090, "Delhi"),
        (19.0760, 72.8777, "Maharashtra"),
        (12.9716, 77.5946, "Karnataka"),
        (34.1526, 77.5771, "Ladakh"),
        (10.0, 65.0, None),  # Arabian Sea
        (12.0, 88.0, None),  # Bay of Bengal
    ],
)
def test_resolve_state_from_point(lat: float, lon: float, expected_state_name: str | None) -> None:
    engine = get_engine()
    sid = resolve_state_from_point(lat, lon, engine=engine)
    if expected_state_name is None:
        assert sid is None
    else:
        assert sid is not None
        with engine.connect() as conn:
            actual_name = conn.execute(
                text("SELECT name FROM core.states WHERE state_id = :sid;"),
                {"sid": sid},
            ).scalar_one()
        assert actual_name == expected_state_name


def test_review_csv_contains_only_below_95_and_not_auto_accepted() -> None:
    assert Path(DEFAULT_REVIEW_CSV).exists()
    df = pd.read_csv(DEFAULT_REVIEW_CSV)
    assert len(df) > 0
    assert (df["token_set_ratio"] < 95.0).all()

    engine = get_engine()
    with engine.connect() as conn:
        auto_sources = {
            row[0]
            for row in conn.execute(
                text(
                    "SELECT DISTINCT source FROM core.name_aliases WHERE entity_type = 'district';"
                )
            ).fetchall()
        }
    assert auto_sources <= {
        "boundary",
        "rto_district_mapping_exact",
        "chargers_csv_exact",
        "rapidfuzz_ge95",
        "manual_approved",
    }
