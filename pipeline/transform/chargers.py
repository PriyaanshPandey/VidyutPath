"""Step 3: Transform raw.chargers_csv -> staging.stations_clean + core.operators."""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
import uuid
from collections import Counter
from dataclasses import dataclass
from typing import Any

import h3
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine
from pipeline.transform.admin_resolver import resolve_district, resolve_state

# Observed OCR / PDF-extraction spacing fixes in EV-Charger/india_ev_charging_raw.csv
OPERATOR_TYPO_FIXES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bcorporat\s+ion\b", re.IGNORECASE), "Corporation"),
    (re.compile(r"\bcorporatio\s+n\b", re.IGNORECASE), "Corporation"),
    (re.compile(r"\bdepartmen\s+t\b", re.IGNORECASE), "Department"),
    (re.compile(r"\bfederatrio\s*n\b", re.IGNORECASE), "Federation"),
    (re.compile(r"\bfederatio\s+n\b", re.IGNORECASE), "Federation"),
    (re.compile(r"\bplug\s*&\s*go\b", re.IGNORECASE), "Plug & Go"),
)

# Canonical uppercase acronyms preserved nicely when normalising operator names
ACRONYM_OPERATORS: dict[str, str] = {
    "iocl": "IOCL",
    "bpcl": "BPCL",
    "hpcl": "HPCL",
    "ntpc": "NTPC",
    "pgcil": "PGCIL",
    "eesl": "EESL",
    "bhel": "BHEL",
    "bel": "BEL",
    "becil": "BECIL",
    "tcil": "TCIL",
    "bbmp": "BBMP",
    "bmtc": "BMTC",
    "bescom": "BESCOM",
    "msedcl": "MSEDCL",
    "uppcl": "UPPCL",
    "hareda": "HAREDA",
    "kerc": "KERC",
    "kseb": "KSEB",
    "ksrtc": "KSRTC",
    "reil": "REIL",
    "ola": "OLA",
    "jbm": "JBM",
    "bpm": "BPM",
    "dpar": "DPAR",
    "ujoy": "UJOY",
    "kazam": "KAZAM",
    "delta": "DELTA",
    "tvesas": "TVESAS",
    "eee taxi": "EEE Taxi",
    "e fill": "E-Fill",
    "e-fill": "E-Fill",
    "reliance bp": "Reliance BP",
    "tata power": "Tata Power",
    "bses yamuna": "BSES Yamuna",
    "tn golf federation": "TN Golf Federation",
    "b g enterprises": "B G Enterprises",
}

# Connector type normalisation based strictly on the 19 observed values in docs/charger_profile.md
CONNECTOR_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^combo.*ccs.*chademo.*type", re.IGNORECASE), "COMBO_CCS2_CHADEMO_TYPE2"),
    (re.compile(r"^combo.*ccs.*chademo", re.IGNORECASE), "COMBO_CCS2_CHADEMO"),
    (re.compile(r"^combo.*ccs.*type", re.IGNORECASE), "COMBO_CCS2_TYPE2"),
    (re.compile(r"^combo.*bharat\s*ac.*type", re.IGNORECASE), "COMBO_BHARAT_AC_TYPE2"),
    (re.compile(r"^lev\s*ac", re.IGNORECASE), "LEV_AC"),
    (re.compile(r"^lev\s*dc", re.IGNORECASE), "LEV_DC"),
    (re.compile(r"^bharat\s*ac", re.IGNORECASE), "BHARAT_AC_001"),
    (re.compile(r"^bharat\s*dc", re.IGNORECASE), "BHARAT_DC_001"),
    (re.compile(r"^ccs(?:\s*-?\s*(?:ii|2))?$", re.IGNORECASE), "CCS2"),
    (re.compile(r"^type\s*-?\s*(?:ii|2)(?:\s*ac)?$", re.IGNORECASE), "TYPE2"),
    (re.compile(r"^chademo$", re.IGNORECASE), "CHADEMO"),
)

_NUMBER_UNIT_RE = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)\s*(kw|w)?\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class TransformResult:
    batch_id: uuid.UUID
    rows_in: int
    rows_out: int
    swapped_coords: int
    parse_notes_by_reason: dict[str, int]


def clean_text(val: Any) -> str:
    """Trim whitespace, normalize Unicode NFKC, and collapse internal whitespace."""
    if val is None:
        return ""
    s = unicodedata.normalize("NFKC", str(val))
    s = s.replace("\u00a0", " ")
    return re.sub(r"\s+", " ", s).strip()


def canonicalise_operator(raw_cpo: str | None) -> tuple[str, str]:
    """Return (operator_id, canonical_name) from raw CPO Name."""
    s = clean_text(raw_cpo)
    if not s:
        return "", ""
    for pat, repl in OPERATOR_TYPO_FIXES:
        s = pat.sub(repl, s)
    s = re.sub(r"\s+", " ", s).strip()
    # Strip trailing corporate suffixes for canonical key while keeping readable display
    key = re.sub(r"[.,]+", " ", s.lower())
    key = re.sub(
        r"\b(pvt\.?\s*ltd\.?|private\s+limited|limited|ltd\.?)\b", "", key, flags=re.IGNORECASE
    )
    key = re.sub(r"\s+", " ", key).strip()
    if not key:
        key = s.lower()

    if key in ACRONYM_OPERATORS:
        canonical = ACRONYM_OPERATORS[key]
    else:
        canonical = " ".join(
            tok.upper() if tok.lower() in {"tn", "bp", "ev", "hp", "ac", "dc"} else tok.title()
            for tok in key.split()
        )
    op_id = f"OP_{hashlib.sha256(key.encode('utf-8')).hexdigest()[:16]}"
    return op_id, canonical


def map_ownership(raw_govt_private: str | None) -> str:
    """Map Govt/Private text -> ('govt' | 'private' | 'unknown')."""
    s = clean_text(raw_govt_private).lower().rstrip(".")
    if s in {"govt", "government", "public", "psu"}:
        return "govt"
    if s in {"private", "pvt"}:
        return "private"
    return "unknown"


def _decimal_places(raw_num: str) -> int:
    s = clean_text(raw_num)
    if "." not in s:
        return 0
    frac = s.split(".", 1)[1]
    frac = re.sub(r"[^0-9]", "", frac)
    return len(frac)


def parse_coordinates(
    raw_lat: str | None,
    raw_lon: str | None,
) -> tuple[float | None, float | None, bool, str, str]:
    """Parse lat/lon, fix unambiguous swaps, and classify geocode quality & coord notes."""
    lat_s = clean_text(raw_lat)
    lon_s = clean_text(raw_lon)
    if not lat_s or not lon_s:
        return None, None, False, "invalid", "missing_coords"

    try:
        lat_val = float(lat_s)
        lon_val = float(lon_s)
    except ValueError:
        return None, None, False, "invalid", "non_numeric_coords"

    if not (math.isfinite(lat_val) and math.isfinite(lon_val)):
        return None, None, False, "invalid", "non_finite_coords"

    if lat_val == 0.0 or lon_val == 0.0:
        return lat_val, lon_val, False, "invalid", "zero_coords"

    if abs(lat_val - lon_val) < 1e-9:
        return lat_val, lon_val, False, "invalid", "lat_equals_lon"

    swapped = False
    note = "ok"
    if 68.0 <= lat_val <= 98.0 and 6.0 <= lon_val <= 38.0:
        lat_val, lon_val = lon_val, lat_val
        swapped = True
        note = "swapped_lat_lon_fixed"
    elif not (6.0 <= lat_val <= 38.0 and 68.0 <= lon_val <= 98.0):
        note = "outside_india_bbox"

    min_dec = min(_decimal_places(lat_s), _decimal_places(lon_s))
    if note == "outside_india_bbox":
        quality = "invalid"
    elif min_dec >= 5:
        quality = "high"
    elif min_dec >= 3:
        quality = "medium"
    else:
        quality = "low"

    return lat_val, lon_val, swapped, quality, note


def parse_connector_type(raw_type: str | None) -> tuple[str | None, str | None]:
    """Parse raw connector string into canonical connector type or (None, reason)."""
    s = clean_text(raw_type)
    if not s:
        return None, "empty_connector_type"
    for pat, canon in CONNECTOR_PATTERNS:
        if pat.match(s):
            return canon, None
    return None, "unmapped_connector_type"


def parse_rating_kw(raw_rating: str | None, *, field_label: str) -> tuple[float | None, str | None]:
    """Parse scalar kW rating from raw text; leaves multi-valued/unparseable values NULL with reason."""
    s = clean_text(raw_rating)
    if not s:
        return None, f"empty_{field_label}"
    if "+" in s or "/" in s or "," in s:
        return None, f"multi_valued_{field_label}"
    m = _NUMBER_UNIT_RE.match(s)
    if not m:
        return None, f"unparseable_{field_label}"
    val = float(m.group(1))
    unit = (m.group(2) or "kw").lower()
    if unit == "w":
        val /= 1000.0
    return val, None


def parse_connector_count(raw_cnt: str | None) -> tuple[int | None, str | None]:
    """Parse integer connector count."""
    s = clean_text(raw_cnt)
    if not s:
        return None, "empty_connector_count"
    try:
        fval = float(s)
        if not math.isfinite(fval) or not fval.is_integer():
            return None, "non_integer_connector_count"
        return int(fval), None
    except ValueError:
        return None, "unparseable_connector_count"


def transform_chargers_batch(
    batch_id: uuid.UUID,
    *,
    source_name: str = "chargers_csv",
    engine: Engine | None = None,
) -> TransformResult:
    """Transform raw.chargers_csv rows for batch_id into staging.stations_clean and core.operators."""
    eng = engine or get_engine()

    with eng.connect() as conn:
        raw_rows = conn.execute(
            text(
                """
                SELECT row_number, cpo_name, govt_private, state, district, city_village,
                       location, latitude, longitude, types_of_chargers_installed_connector,
                       charger_rating, connector_rating, no_of_connector,
                       source_file, file_hash
                FROM raw.chargers_csv
                WHERE batch_id = :bid
                ORDER BY row_number;
                """
            ),
            {"bid": str(batch_id)},
        ).fetchall()

    if not raw_rows:
        return TransformResult(
            batch_id=batch_id,
            rows_in=0,
            rows_out=0,
            swapped_coords=0,
            parse_notes_by_reason={},
        )

    # Pre-resolve unique stated states and (state_id, district) pairs for fast throughput
    unique_states = {clean_text(r[3]) for r in raw_rows}
    state_cache: dict[str, tuple[str | None, float, str]] = {
        s: resolve_state(s, engine=eng) for s in unique_states
    }

    # Spatial state lookup for all valid coordinate rows in a single PostGIS temp-table join
    coord_parsed: dict[int, tuple[float | None, float | None, bool, str, str]] = {}
    valid_bbox_pts: list[dict[str, object]] = []
    for r in raw_rows:
        rnum = int(r[0])
        lat_v, lon_v, swp, qual, cnote = parse_coordinates(r[7], r[8])
        coord_parsed[rnum] = (lat_v, lon_v, swp, qual, cnote)
        if (
            lat_v is not None
            and lon_v is not None
            and cnote in {"ok", "swapped_lat_lon_fixed"}
            and 6.0 <= lat_v <= 38.0
            and 68.0 <= lon_v <= 98.0
        ):
            valid_bbox_pts.append({"row_number": rnum, "lat": lat_v, "lon": lon_v})

    poly_state_map: dict[int, tuple[str | None, float]] = {}
    if valid_bbox_pts:
        with eng.connect() as conn:
            conn.execute(
                text(
                    "CREATE TEMP TABLE _tx_pts (row_number INT PRIMARY KEY, lat DOUBLE PRECISION, lon DOUBLE PRECISION);"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO _tx_pts (row_number, lat, lon) VALUES (:row_number, :lat, :lon);"
                ),
                valid_bbox_pts,
            )
            # First exact ST_Contains
            contained = conn.execute(
                text(
                    """
                    SELECT p.row_number, s.state_id
                    FROM _tx_pts p
                    JOIN core.states s
                      ON ST_Contains(s.geom, ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326));
                    """
                )
            ).fetchall()
            for rnum, sid in contained:
                poly_state_map[int(rnum)] = (str(sid), 0.0)

            # For bbox points outside simplified polygon, compute distance to nearest state polygon
            outside_res = conn.execute(
                text(
                    """
                    SELECT p.row_number,
                           nearest.state_id,
                           nearest.dist_m
                    FROM _tx_pts p
                    CROSS JOIN LATERAL (
                        SELECT s.state_id,
                               ST_Distance(
                                   s.geom::geography,
                                   ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326)::geography
                               ) AS dist_m
                        FROM core.states s
                        ORDER BY s.geom <-> ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326)
                        LIMIT 1
                    ) AS nearest
                    WHERE NOT EXISTS (
                        SELECT 1 FROM core.states s
                        WHERE ST_Contains(s.geom, ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326))
                    );
                    """
                )
            ).fetchall()
            for rnum, nsid, dm in outside_res:
                poly_state_map[int(rnum)] = (str(nsid), float(dm))

    # Resolve districts using cached (state_id, district_raw)
    district_pairs: set[tuple[str | None, str]] = set()
    for r in raw_rows:
        rnum = int(r[0])
        st_raw = clean_text(r[3])
        dt_raw = clean_text(r[4])
        stated_sid, _, _ = state_cache[st_raw]
        poly_sid, poly_dist = poly_state_map.get(rnum, (None, 999_999.0))
        eff_sid = stated_sid or (poly_sid if poly_dist <= 5000.0 else None)
        district_pairs.add((eff_sid, dt_raw))

    district_cache: dict[tuple[str | None, str], tuple[str | None, float, str]] = {
        (sid, dt): resolve_district(dt, sid, engine=eng) for sid, dt in district_pairs
    }

    operators_to_upsert: dict[str, tuple[str, str]] = {}
    parse_reasons: Counter[str] = Counter()
    swapped_count = 0
    staging_rows: list[dict[str, Any]] = []

    for r in raw_rows:
        rnum = int(r[0])
        cpo_raw = clean_text(r[1])
        gov_raw = clean_text(r[2])
        st_raw = clean_text(r[3])
        dt_raw = clean_text(r[4])
        city_val = clean_text(r[5])
        loc_val = clean_text(r[6])
        raw_conn_type = clean_text(r[9])
        raw_chg_rat = clean_text(r[10])
        raw_con_rat = clean_text(r[11])
        raw_con_cnt = clean_text(r[12])
        source_file = str(r[13])
        file_hash = str(r[14])

        op_id, op_canon = canonicalise_operator(cpo_raw)
        ownership = map_ownership(gov_raw)
        if op_id:
            prev = operators_to_upsert.get(op_id)
            if prev is None or (prev[1] == "unknown" and ownership != "unknown"):
                operators_to_upsert[op_id] = (op_canon, ownership)

        lat_v, lon_v, swapped, geocode_qual, coord_note = coord_parsed[rnum]
        if swapped:
            swapped_count += 1

        stated_sid, st_conf, st_meth = state_cache[st_raw]
        poly_info = poly_state_map.get(rnum)
        resolved_poly_sid: str | None = None
        if poly_info is not None:
            p_sid, p_dist = poly_info
            if p_dist == 0.0:
                resolved_poly_sid = p_sid
            elif p_dist <= 5000.0:
                resolved_poly_sid = p_sid
                if coord_note == "ok":
                    coord_note = f"coastal_border_tolerance:{p_dist:.1f}m"
            else:
                coord_note = f"outside_india_polygon:{p_dist:.0f}m"

        if stated_sid is not None:
            eff_sid, eff_st_meth, eff_st_conf = stated_sid, st_meth, st_conf
        elif resolved_poly_sid is not None:
            eff_sid, eff_st_meth, eff_st_conf = resolved_poly_sid, "spatial_st_contains", 0.95
        else:
            eff_sid, eff_st_meth, eff_st_conf = None, st_meth, 0.0

        did, dt_conf, dt_meth = district_cache.get((eff_sid, dt_raw), (None, 0.0, "unmatched"))

        conn_type, conn_err = parse_connector_type(raw_conn_type)
        chg_kw, chg_err = parse_rating_kw(raw_chg_rat, field_label="charger_rating")
        con_kw, con_err = parse_rating_kw(raw_con_rat, field_label="connector_rating")
        con_cnt, cnt_err = parse_connector_count(raw_con_cnt)

        row_reasons = [e for e in (conn_err, chg_err, con_err, cnt_err) if e is not None]
        for err in row_reasons:
            parse_reasons[err] += 1

        st_name = f"{op_canon} - {loc_val}".strip(" -") if op_canon or loc_val else "EV Station"
        h3_cell = (
            h3.latlng_to_cell(lat_v, lon_v, 8)
            if lat_v is not None
            and lon_v is not None
            and -90.0 <= lat_v <= 90.0
            and -180.0 <= lon_v <= 180.0
            else None
        )
        has_valid_geom = (
            lat_v is not None
            and lon_v is not None
            and -90.0 <= lat_v <= 90.0
            and -180.0 <= lon_v <= 180.0
        )

        staging_rows.append(
            {
                "batch_id": str(batch_id),
                "row_number": rnum,
                "source_name": source_name,
                "source_file": source_file,
                "file_hash": file_hash,
                "source_record_ref": f"{source_name}:{file_hash[:12]}:{rnum}",
                "cpo_name_raw": cpo_raw,
                "operator_id": op_id or None,
                "operator_canonical": op_canon or None,
                "ownership": ownership,
                "station_name": st_name,
                "name_normalised": st_name.lower().strip(),
                "state_raw": st_raw,
                "stated_state_id": stated_sid,
                "poly_state_id": resolved_poly_sid,
                "state_id": eff_sid,
                "state_resolve_method": eff_st_meth,
                "state_resolve_confidence": eff_st_conf,
                "district_raw": dt_raw,
                "district_id": did,
                "district_resolve_method": dt_meth,
                "district_resolve_confidence": dt_conf,
                "city_village": city_val,
                "address_text": loc_val,
                "latitude": lat_v if has_valid_geom else None,
                "longitude": lon_v if has_valid_geom else None,
                "coords_swapped": swapped,
                "geocode_quality": geocode_qual,
                "coord_notes": coord_note,
                "connector_type": conn_type,
                "charger_rating_kw": chg_kw,
                "connector_rating_kw": con_kw,
                "connector_count": con_cnt,
                "raw_text_charger_type": raw_conn_type,
                "raw_text_charger_rating": raw_chg_rat,
                "raw_text_connector_rating": raw_con_rat,
                "parse_reason": ";".join(row_reasons) if row_reasons else None,
                "h3_block": h3_cell,
            }
        )

    with eng.begin() as conn:
        if operators_to_upsert:
            op_sql = text(
                """
                INSERT INTO core.operators (operator_id, name_canonical, ownership)
                VALUES (:operator_id, :name_canonical, :ownership)
                ON CONFLICT (operator_id) DO UPDATE
                SET ownership = CASE
                    WHEN core.operators.ownership = 'unknown' THEN EXCLUDED.ownership
                    ELSE core.operators.ownership
                END;
                """
            )
            conn.execute(
                op_sql,
                [
                    {"operator_id": oid, "name_canonical": cname, "ownership": own}
                    for oid, (cname, own) in operators_to_upsert.items()
                ],
            )

        conn.execute(
            text("DELETE FROM staging.stations_clean WHERE batch_id = :bid;"),
            {"bid": str(batch_id)},
        )

        insert_stg_sql = text(
            """
            INSERT INTO staging.stations_clean (
                batch_id, row_number, source_name, source_file, file_hash, source_record_ref,
                cpo_name_raw, operator_id, operator_canonical, ownership,
                station_name, name_normalised,
                state_raw, stated_state_id, poly_state_id, state_id,
                state_resolve_method, state_resolve_confidence,
                district_raw, district_id, district_resolve_method, district_resolve_confidence,
                city_village, address_text,
                latitude, longitude, geom,
                coords_swapped, geocode_quality, coord_notes,
                connector_type, charger_rating_kw, connector_rating_kw, connector_count,
                raw_text_charger_type, raw_text_charger_rating, raw_text_connector_rating,
                parse_reason, h3_block, validation_status
            )
            VALUES (
                :batch_id, :row_number, :source_name, :source_file, :file_hash, :source_record_ref,
                :cpo_name_raw, :operator_id, :operator_canonical, :ownership,
                :station_name, :name_normalised,
                :state_raw, :stated_state_id, :poly_state_id, :state_id,
                :state_resolve_method, :state_resolve_confidence,
                :district_raw, :district_id, :district_resolve_method, :district_resolve_confidence,
                :city_village, :address_text,
                :latitude, :longitude,
                CASE
                    WHEN CAST(:latitude AS DOUBLE PRECISION) IS NOT NULL
                     AND CAST(:longitude AS DOUBLE PRECISION) IS NOT NULL
                    THEN ST_SetSRID(
                        ST_MakePoint(
                            CAST(:longitude AS DOUBLE PRECISION),
                            CAST(:latitude AS DOUBLE PRECISION)
                        ),
                        4326
                    )
                    ELSE NULL
                END,
                :coords_swapped, :geocode_quality, :coord_notes,
                :connector_type, :charger_rating_kw, :connector_rating_kw, :connector_count,
                :raw_text_charger_type, :raw_text_charger_rating, :raw_text_connector_rating,
                :parse_reason, :h3_block, 'pending'
            );
            """
        )
        chunk_size = 5000
        for start in range(0, len(staging_rows), chunk_size):
            conn.execute(insert_stg_sql, staging_rows[start : start + chunk_size])

    return TransformResult(
        batch_id=batch_id,
        rows_in=len(raw_rows),
        rows_out=len(staging_rows),
        swapped_coords=swapped_count,
        parse_notes_by_reason=dict(parse_reasons),
    )
