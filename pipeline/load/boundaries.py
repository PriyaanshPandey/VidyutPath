"""Load India ADM1/ADM2 boundaries, populate core.name_aliases, and generate district alias review CSV."""

from __future__ import annotations

import csv
import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
from rapidfuzz import fuzz
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine
from pipeline.transform.name_normaliser import normalise_name

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_STATES_SRC = REPO_ROOT / "data" / "boundaries" / "india_states.geojson"
DEFAULT_DISTRICTS_SRC = REPO_ROOT / "data" / "boundaries" / "india_districts.geojson"
DEFAULT_REFERENCE_DIR = REPO_ROOT / "data_lake" / "reference"
DEFAULT_RTO_MAP_CSV = REPO_ROOT / "EV-Population" / "vahan" / "rto_district_mapping.csv"
DEFAULT_CHARGERS_CSV = REPO_ROOT / "EV-Charger" / "india_ev_charging_raw.csv"
DEFAULT_REVIEW_CSV = DEFAULT_REFERENCE_DIR / "district_alias_review.csv"
DEFAULT_APPROVED_CSV = DEFAULT_REFERENCE_DIR / "district_alias_approved.csv"

# Manual historical, alternate, merged, and split state variants (Task 3: source='manual').
# Keys are matched via case-insensitive/normalised target state name in india_states.geojson.
MANUAL_STATE_ALIASES: dict[str, tuple[str, ...]] = {
    "Odisha": ("Orissa", "OR", "OD", "IN-OD", "IN-OR"),
    "Uttarakhand": ("Uttaranchal", "Uttrakhand", "UK", "UA", "IN-UK"),
    "Puducherry": ("Pondicherry", "Pondichery", "PY", "IN-PY"),
    "Delhi": (
        "NCT of Delhi",
        "Delhi NCT",
        "National Capital Territory of Delhi",
        "New Delhi",
        "DL",
        "IN-DL",
    ),
    "Dadra and Nagar Haveli and Daman and Diu": (
        "Dadra and Nagar Haveli",
        "Dadra & Nagar Haveli",
        "Daman and Diu",
        "Daman & Diu",
        "DNH and DD",
        "DNH & DD",
        "UT of DNH and DD",
        "UT of D&NH and D&D",
        "D&NH and D&D",
        "Dadra Nagar Haveli Daman Diu",
        "DN",
        "DD",
        "DNH",
        "DNHDD",
        "IN-DD",
    ),
    "Jammu & Kashmir": (
        "Jammu and Kashmir",
        "J&K",
        "J & K",
        "Jammu Kashmir",
        "JK",
        "IN-JK",
    ),
    "Ladakh": ("Ladakh UT", "LA", "IN-LA"),
    "Andaman & Nicobar": (
        "Andaman and Nicobar",
        "Andaman and Nicobar Islands",
        "Andaman & Nicobar Island",
        "A&N Islands",
        "A & N Islands",
        "AN",
        "IN-AN",
    ),
    "Telangana": ("Telangana State", "TG", "TS", "IN-TG"),
    "Tamil Nadu": ("Tamilnadu", "TN", "IN-TN"),
    "Chhattisgarh": ("Chattisgarh", "CG", "CT", "IN-CG"),
    "Arunachal Pradesh": ("AR", "IN-AR"),
    "Andhra Pradesh": ("AP", "IN-AP"),
    "Assam": ("AS", "IN-AS"),
    "Bihar": ("BR", "IN-BR"),
    "Chandigarh": ("CH", "IN-CH"),
    "Goa": ("GA", "IN-GA"),
    "Gujarat": ("GJ", "IN-GJ"),
    "Haryana": ("HR", "IN-HR"),
    "Himachal Pradesh": ("HP", "IN-HP"),
    "Jharkhand": ("JH", "IN-JH"),
    "Karnataka": ("KA", "IN-KA"),
    "Kerala": ("KL", "IN-KL"),
    "Lakshadweep": ("LD", "IN-LD"),
    "Madhya Pradesh": ("MP", "IN-MP"),
    "Maharashtra": ("MH", "IN-MH"),
    "Manipur": ("MN", "IN-MN"),
    "Meghalaya": ("ML", "IN-ML"),
    "Mizoram": ("MZ", "IN-MZ"),
    "Nagaland": ("NL", "IN-NL"),
    "Punjab": ("PB", "IN-PB"),
    "Rajasthan": ("RJ", "IN-RJ"),
    "Sikkim": ("SK", "IN-SK"),
    "Tripura": ("TR", "IN-TR"),
    "Uttar Pradesh": ("UP", "IN-UP"),
    "West Bengal": ("WB", "IN-WB"),
}


@dataclass(frozen=True)
class BoundaryLoadSummary:
    states_loaded: int
    districts_loaded: int
    invalid_state_geoms: int
    invalid_district_geoms: int
    manual_state_aliases: int
    district_aliases_accepted: int
    district_aliases_review: int
    review_csv_path: Path


def ensure_reference_boundaries(
    *,
    states_src: Path = DEFAULT_STATES_SRC,
    districts_src: Path = DEFAULT_DISTRICTS_SRC,
    reference_dir: Path = DEFAULT_REFERENCE_DIR,
) -> tuple[Path, Path]:
    """Keep full-resolution boundary GeoJSONs in data_lake/reference/."""
    reference_dir.mkdir(parents=True, exist_ok=True)
    ref_states = reference_dir / "india_states.geojson"
    ref_districts = reference_dir / "india_districts.geojson"

    if states_src.exists() and (
        not ref_states.exists() or ref_states.stat().st_size != states_src.stat().st_size
    ):
        shutil.copy2(states_src, ref_states)
    if districts_src.exists() and (
        not ref_districts.exists() or ref_districts.stat().st_size != districts_src.stat().st_size
    ):
        shutil.copy2(districts_src, ref_districts)

    if not ref_states.exists() or not ref_districts.exists():
        raise FileNotFoundError(
            f"Boundary GeoJSONs missing in {states_src.parent} and {reference_dir}"
        )
    return ref_states, ref_districts


def _upsert_alias(
    conn: Any,
    *,
    entity_type: str,
    alias_text_normalised: str,
    entity_id: str,
    source: str,
    state_id: str | None = None,
) -> None:
    if not alias_text_normalised:
        return
    conn.execute(
        text(
            """
            INSERT INTO core.name_aliases (
                entity_type, alias_text_normalised, entity_id, source, state_id
            )
            VALUES (:entity_type, :alias_text_normalised, :entity_id, :source, :state_id)
            ON CONFLICT ON CONSTRAINT uq_core_name_aliases DO UPDATE
            SET state_id = COALESCE(EXCLUDED.state_id, core.name_aliases.state_id);
            """
        ),
        {
            "entity_type": entity_type,
            "alias_text_normalised": alias_text_normalised,
            "entity_id": entity_id,
            "source": source,
            "state_id": state_id,
        },
    )


def load_states_and_districts(
    engine: Engine | None = None,
    *,
    states_src: Path = DEFAULT_STATES_SRC,
    districts_src: Path = DEFAULT_DISTRICTS_SRC,
    reference_dir: Path = DEFAULT_REFERENCE_DIR,
    simplify_tolerance: float = 0.001,
) -> tuple[int, int, int, int]:
    """Load 36 states & 735 districts into core.states / core.districts with PostGIS validation."""
    eng = engine or get_engine()
    ref_states, ref_districts = ensure_reference_boundaries(
        states_src=states_src,
        districts_src=districts_src,
        reference_dir=reference_dir,
    )

    states_gdf = gpd.read_file(ref_states).to_crs(epsg=4326)
    districts_gdf = gpd.read_file(ref_districts).to_crs(epsg=4326)

    # Spatially attach parent state_id to each district via representative point (+ nearest fallback)
    dist_pts = districts_gdf[["shapeID", "shapeName", "geometry"]].copy()
    dist_pts["geometry"] = dist_pts.geometry.representative_point()
    joined = gpd.sjoin(
        dist_pts,
        states_gdf[["shapeID", "geometry"]].rename(columns={"shapeID": "parent_state_id"}),
        how="left",
        predicate="within",
    )
    districts_gdf["parent_state_id"] = joined["parent_state_id"].fillna("").values
    missing_mask = districts_gdf["parent_state_id"] == ""
    if bool(missing_mask.any()):
        nj = gpd.sjoin_nearest(
            dist_pts.loc[missing_mask, ["shapeID", "geometry"]].to_crs(epsg=3857),
            states_gdf[["shapeID", "geometry"]]
            .rename(columns={"shapeID": "parent_state_id"})
            .to_crs(epsg=3857),
            how="left",
        )
        districts_gdf.loc[missing_mask, "parent_state_id"] = nj["parent_state_id"].values

    states_raw_json = json.loads(ref_states.read_text(encoding="utf-8"))
    state_geom_by_id = {
        str(feat["properties"]["shapeID"]): json.dumps(feat["geometry"])
        for feat in states_raw_json["features"]
    }
    districts_raw_json = json.loads(ref_districts.read_text(encoding="utf-8"))
    dist_geom_by_id = {
        str(feat["properties"]["shapeID"]): json.dumps(feat["geometry"])
        for feat in districts_raw_json["features"]
    }

    upsert_state_sql = text(
        """
        INSERT INTO core.states (state_id, name, code, geom)
        VALUES (
            :state_id,
            :name,
            :code,
            ST_Multi(
                ST_CollectionExtract(
                    ST_MakeValid(
                        ST_SimplifyPreserveTopology(
                            ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(:geojson), 4326)),
                            :tol
                        )
                    ),
                    3
                )
            )
        )
        ON CONFLICT (state_id) DO UPDATE
        SET name = EXCLUDED.name,
            code = EXCLUDED.code,
            geom = EXCLUDED.geom;
        """
    )

    upsert_dist_sql = text(
        """
        INSERT INTO core.districts (district_id, state_id, name, geom)
        VALUES (
            :district_id,
            :state_id,
            :name,
            ST_Multi(
                ST_CollectionExtract(
                    ST_MakeValid(
                        ST_SimplifyPreserveTopology(
                            ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(:geojson), 4326)),
                            :tol
                        )
                    ),
                    3
                )
            )
        )
        ON CONFLICT (district_id) DO UPDATE
        SET state_id = EXCLUDED.state_id,
            name = EXCLUDED.name,
            geom = EXCLUDED.geom;
        """
    )

    with eng.begin() as conn:
        for _, row in states_gdf.iterrows():
            sid = str(row["shapeID"])
            sname = str(row["shapeName"]).strip()
            scode = str(row["shapeISO"]).strip() or sid
            conn.execute(
                upsert_state_sql,
                {
                    "state_id": sid,
                    "name": sname,
                    "code": scode,
                    "geojson": state_geom_by_id[sid],
                    "tol": simplify_tolerance,
                },
            )
            _upsert_alias(
                conn,
                entity_type="state",
                alias_text_normalised=normalise_name(sname),
                entity_id=sid,
                source="boundary",
                state_id=sid,
            )

        for _, row in districts_gdf.iterrows():
            did = str(row["shapeID"])
            dname = str(row["shapeName"]).strip()
            parent_sid = str(row["parent_state_id"])
            conn.execute(
                upsert_dist_sql,
                {
                    "district_id": did,
                    "state_id": parent_sid,
                    "name": dname,
                    "geojson": dist_geom_by_id[did],
                    "tol": simplify_tolerance,
                },
            )
            _upsert_alias(
                conn,
                entity_type="district",
                alias_text_normalised=normalise_name(dname),
                entity_id=did,
                source="boundary",
                state_id=parent_sid,
            )

        invalid_st = int(
            conn.execute(
                text(
                    "SELECT COUNT(*) FROM core.states "
                    "WHERE NOT ST_IsValid(geom) OR ST_IsEmpty(geom) OR ST_SRID(geom) != 4326;"
                )
            ).scalar_one()
        )
        invalid_dt = int(
            conn.execute(
                text(
                    "SELECT COUNT(*) FROM core.districts "
                    "WHERE NOT ST_IsValid(geom) OR ST_IsEmpty(geom) OR ST_SRID(geom) != 4326;"
                )
            ).scalar_one()
        )
        st_count = int(conn.execute(text("SELECT COUNT(*) FROM core.states;")).scalar_one())
        dt_count = int(conn.execute(text("SELECT COUNT(*) FROM core.districts;")).scalar_one())

    return st_count, dt_count, invalid_st, invalid_dt


def populate_manual_state_aliases(engine: Engine | None = None) -> int:
    """Populate core.name_aliases for state historical/alternate/merged variants (source='manual')."""
    eng = engine or get_engine()
    inserted = 0
    with eng.begin() as conn:
        state_rows = conn.execute(text("SELECT state_id, name FROM core.states;")).fetchall()
        name_to_id = {str(name): str(sid) for sid, name in state_rows}

        for canonical_name, variants in MANUAL_STATE_ALIASES.items():
            sid = name_to_id.get(canonical_name)
            if not sid:
                continue
            for raw_variant in (canonical_name, *variants):
                # Store both raw-lowered punctuation-stripped alias AND normalised alias
                raw_clean = " ".join(
                    raw_variant.lower().replace("&", " and ").replace("-", " ").split()
                )
                norm_clean = normalise_name(raw_variant)
                for alias_val in {raw_clean, norm_clean}:
                    if alias_val:
                        _upsert_alias(
                            conn,
                            entity_type="state",
                            alias_text_normalised=alias_val,
                            entity_id=sid,
                            source="manual",
                            state_id=sid,
                        )
                        inserted += 1
    return inserted


def build_district_aliases_and_review(
    engine: Engine | None = None,
    *,
    rto_map_csv: Path = DEFAULT_RTO_MAP_CSV,
    chargers_csv: Path = DEFAULT_CHARGERS_CSV,
    review_csv: Path = DEFAULT_REVIEW_CSV,
    auto_accept_threshold: float = 95.0,
) -> tuple[int, int]:
    """Generate district aliases from boundaries + RTO map + chargers CSV.

    Exact normalised matches and rapidfuzz token_set_ratio >= 95 are accepted into
    core.name_aliases; anything < 95 is written to data_lake/reference/district_alias_review.csv.
    """
    from pipeline.transform.admin_resolver import resolve_state

    eng = engine or get_engine()
    with eng.connect() as conn:
        state_names = {
            str(r[0]): str(r[1])
            for r in conn.execute(text("SELECT state_id, name FROM core.states;")).fetchall()
        }
        dist_rows = conn.execute(
            text("SELECT district_id, state_id, name FROM core.districts;")
        ).fetchall()

    # Build per-state lookup: normalised canonical name -> (district_id, canonical_name)
    by_state: dict[str, list[tuple[str, str, str]]] = {}
    for did, sid, dname in dist_rows:
        norm_d = normalise_name(str(dname))
        by_state.setdefault(str(sid), []).append((str(did), str(dname), norm_d))

    # Collect unique (source_dataset, raw_state, raw_district) pairs
    candidates: list[tuple[str, str, str]] = []
    seen_pairs: set[tuple[str, str, str]] = set()

    if rto_map_csv.exists():
        rto_df = pd.read_csv(rto_map_csv, usecols=["state", "district"]).dropna()
        for _, r in rto_df.iterrows():
            st_raw = str(r["state"]).strip()
            dt_raw = str(r["district"]).strip()
            if st_raw and dt_raw:
                key = ("rto_district_mapping", st_raw, dt_raw)
                if key not in seen_pairs:
                    seen_pairs.add(key)
                    candidates.append(key)

    if chargers_csv.exists():
        ch_df = pd.read_csv(chargers_csv, usecols=["State", "District"]).dropna()
        for _, r in ch_df.iterrows():
            st_raw = str(r["State"]).strip()
            dt_raw = str(r["District"]).strip()
            if st_raw and dt_raw:
                key = ("chargers_csv", st_raw, dt_raw)
                if key not in seen_pairs:
                    seen_pairs.add(key)
                    candidates.append(key)

    accepted_count = 0
    review_rows: list[dict[str, Any]] = []
    seen_review_keys: set[tuple[str, str]] = set()

    with eng.begin() as conn:
        for src_name, raw_state, raw_dist in sorted(candidates):
            sid, _, _ = resolve_state(raw_state, engine=eng)
            if not sid or sid not in by_state:
                review_rows.append(
                    {
                        "source_dataset": src_name,
                        "raw_state": raw_state,
                        "state_id": sid or "",
                        "state_name": state_names.get(sid or "", ""),
                        "raw_district": raw_dist,
                        "normalised_district": normalise_name(raw_dist),
                        "suggested_district_id": "",
                        "suggested_district_name": "",
                        "token_set_ratio": 0.0,
                        "approved_district_id": "",
                        "decision": "review_state_unresolved",
                        "notes": "State could not be mapped to core.states",
                    }
                )
                continue

            norm_d = normalise_name(raw_dist)
            if not norm_d:
                continue

            state_dists = by_state[sid]
            exact_hits = [d for d in state_dists if d[2] == norm_d]
            if exact_hits:
                did, _, _ = exact_hits[0]
                _upsert_alias(
                    conn,
                    entity_type="district",
                    alias_text_normalised=norm_d,
                    entity_id=did,
                    source=f"{src_name}_exact",
                    state_id=sid,
                )
                accepted_count += 1
                continue

            # Score against all districts in the same state using rapidfuzz token_set_ratio
            scored = []
            for did, dname, cand_norm in state_dists:
                tset = float(fuzz.token_set_ratio(norm_d, cand_norm))
                tsort = float(fuzz.token_sort_ratio(norm_d, cand_norm))
                scored.append((tset, tsort, did, dname))
            scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
            best_set, _, best_did, best_dname = scored[0]

            if best_set >= auto_accept_threshold:
                _upsert_alias(
                    conn,
                    entity_type="district",
                    alias_text_normalised=norm_d,
                    entity_id=best_did,
                    source="rapidfuzz_ge95",
                    state_id=sid,
                )
                accepted_count += 1
            else:
                rkey = (sid, norm_d)
                if rkey not in seen_review_keys:
                    seen_review_keys.add(rkey)
                    review_rows.append(
                        {
                            "source_dataset": src_name,
                            "raw_state": raw_state,
                            "state_id": sid,
                            "state_name": state_names.get(sid, ""),
                            "raw_district": raw_dist,
                            "normalised_district": norm_d,
                            "suggested_district_id": best_did,
                            "suggested_district_name": best_dname,
                            "token_set_ratio": round(best_set, 2),
                            "approved_district_id": "",
                            "decision": "",
                            "notes": "",
                        }
                    )

    review_csv.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "source_dataset",
        "raw_state",
        "state_id",
        "state_name",
        "raw_district",
        "normalised_district",
        "suggested_district_id",
        "suggested_district_name",
        "token_set_ratio",
        "approved_district_id",
        "decision",
        "notes",
    ]
    with review_csv.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(review_rows)

    return accepted_count, len(review_rows)


def import_approved_district_aliases(
    approved_csv: Path = DEFAULT_APPROVED_CSV,
    *,
    engine: Engine | None = None,
) -> int:
    """Import human-approved district aliases from data_lake/reference/district_alias_approved.csv."""
    if not approved_csv.exists():
        return 0
    eng = engine or get_engine()
    df = pd.read_csv(approved_csv)
    imported = 0
    with eng.begin() as conn:
        for _, row in df.iterrows():
            did = str(row.get("approved_district_id") or "").strip()
            sid = str(row.get("state_id") or "").strip() or None
            raw_dist = str(row.get("raw_district") or "").strip()
            norm_d = str(row.get("normalised_district") or "").strip() or normalise_name(raw_dist)
            if not did or not norm_d:
                continue
            _upsert_alias(
                conn,
                entity_type="district",
                alias_text_normalised=norm_d,
                entity_id=did,
                source="manual_approved",
                state_id=sid,
            )
            imported += 1
    return imported


def run_phase2_boundary_pipeline(engine: Engine | None = None) -> BoundaryLoadSummary:
    """Execute full Phase 2 boundary load, state aliases, and district alias/review generation."""
    eng = engine or get_engine()
    st_n, dt_n, inv_st, inv_dt = load_states_and_districts(eng)
    manual_n = populate_manual_state_aliases(eng)
    acc_n, rev_n = build_district_aliases_and_review(eng)
    return BoundaryLoadSummary(
        states_loaded=st_n,
        districts_loaded=dt_n,
        invalid_state_geoms=inv_st,
        invalid_district_geoms=inv_dt,
        manual_state_aliases=manual_n,
        district_aliases_accepted=acc_n,
        district_aliases_review=rev_n,
        review_csv_path=DEFAULT_REVIEW_CSV,
    )
