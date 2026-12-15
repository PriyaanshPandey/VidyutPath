"""Step 4: H3-blocked spatial + fuzzy deduplication of staging.stations_clean."""

from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from dataclasses import dataclass, field
from typing import Any

import h3
from rapidfuzz import fuzz
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine

EARTH_RADIUS_M = 6_371_000.0
DEDUPE_DISTANCE_M = 50.0
OPERATOR_FUZZY_MIN = 85.0
LOCATION_FUZZY_MIN = 60.0


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in meters between two WGS84 points."""
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(a)))


def deterministic_station_id(lat: float, lon: float, canonical_operator: str) -> str:
    """Compute stable deterministic station_id from rounded (5 decimals) lat/lon + canonical operator."""
    key = f"{lat:.5f}|{lon:.5f}|{canonical_operator.strip().lower()}"
    return f"ST_{hashlib.sha256(key.encode('utf-8')).hexdigest()[:24]}"


def deterministic_unit_id(
    station_id: str,
    connector_type: str | None,
    charger_rating_kw: float | None,
    connector_rating_kw: float | None,
    connector_count: int,
    raw_text_charger_type: str | None,
    raw_text_rating: str | None,
) -> str:
    """Compute stable unit_id for a unique charger configuration at a station."""
    payload = "|".join(
        [
            station_id,
            str(connector_type or ""),
            f"{charger_rating_kw:.3f}" if charger_rating_kw is not None else "",
            f"{connector_rating_kw:.3f}" if connector_rating_kw is not None else "",
            str(connector_count),
            str(raw_text_charger_type or ""),
            str(raw_text_rating or ""),
        ]
    )
    return f"UN_{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:20]}"


def _norm_loc_text(val: str | None) -> str:
    if not val:
        return ""
    s = re.sub(r"[^a-z0-9\s]+", " ", val.lower())
    return re.sub(r"\s+", " ", s).strip()


@dataclass(frozen=True)
class DedupeUnit:
    unit_id: str
    connector_type: str | None
    charger_rating_kw: float | None
    connector_rating_kw: float | None
    connector_count: int
    raw_text_charger_type: str | None
    raw_text_rating: str | None


@dataclass
class DedupeStation:
    station_id: str
    operator_id: str
    operator_canonical: str
    name: str
    address_text: str
    city_village: str
    state_id: str | None
    district_id: str | None
    latitude: float
    longitude: float
    geocode_quality: str
    source: str
    member_refs: list[str] = field(default_factory=list)
    units: list[DedupeUnit] = field(default_factory=list)


@dataclass(frozen=True)
class DedupeResult:
    batch_id: uuid.UUID
    stations_before: int
    stations_after: int
    merges_count: int
    charger_units_total: int
    stations: list[DedupeStation]


class _UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            if ra < rb:
                self.parent[rb] = ra
            else:
                self.parent[ra] = rb


def dedupe_chargers_batch(
    batch_id: uuid.UUID,
    *,
    source_name: str = "chargers_csv",
    distance_m: float = DEDUPE_DISTANCE_M,
    engine: Engine | None = None,
) -> DedupeResult:
    """Cluster duplicate valid/warning charger rows via H3-8 blocking, 50m proximity, operator & location similarity."""
    eng = engine or get_engine()

    with eng.connect() as conn:
        rows = (
            conn.execute(
                text(
                    """
                SELECT row_number, source_record_ref, operator_id, operator_canonical,
                       station_name, address_text, city_village, state_id, district_id,
                       latitude, longitude, geocode_quality, h3_block,
                       connector_type, charger_rating_kw, connector_rating_kw, connector_count,
                       raw_text_charger_type, raw_text_charger_rating, raw_text_connector_rating
                FROM staging.stations_clean
                WHERE batch_id = :bid
                  AND validation_status IN ('valid', 'warning')
                ORDER BY row_number;
                """
                ),
                {"bid": str(batch_id)},
            )
            .mappings()
            .all()
        )

    n = len(rows)
    if n == 0:
        with eng.begin() as conn:
            conn.execute(
                text("DELETE FROM staging.dedupe_audit WHERE batch_id = :bid;"),
                {"bid": str(batch_id)},
            )
        return DedupeResult(
            batch_id=batch_id,
            stations_before=0,
            stations_after=0,
            merges_count=0,
            charger_units_total=0,
            stations=[],
        )

    recs = [dict(r) for r in rows]
    loc_norms = [
        _norm_loc_text(r["address_text"]) or _norm_loc_text(r["city_village"]) for r in recs
    ]
    op_norms = [str(r["operator_canonical"] or "").strip().lower() for r in recs]

    # Spatial H3-8 blocking index
    blocks: dict[str, list[int]] = {}
    for idx, r in enumerate(recs):
        cell = r.get("h3_block") or h3.latlng_to_cell(
            float(r["latitude"]), float(r["longitude"]), 8
        )
        r["h3_block"] = cell
        blocks.setdefault(cell, []).append(idx)

    uf = _UnionFind(n)
    pair_logs: dict[tuple[int, int], dict[str, Any]] = {}

    for i in range(n):
        lat_i = float(recs[i]["latitude"])
        lon_i = float(recs[i]["longitude"])
        op_id_i = recs[i]["operator_id"]
        op_i = op_norms[i]
        loc_i = loc_norms[i]
        cell_i = str(recs[i]["h3_block"])

        neighbor_cells = h3.grid_disk(cell_i, 1)
        for ncell in neighbor_cells:
            for j in blocks.get(ncell, ()):
                if j <= i:
                    continue
                lat_j = float(recs[j]["latitude"])
                lon_j = float(recs[j]["longitude"])
                # Fast bounding pre-filter (~60m in lat deg) before haversine
                if abs(lat_i - lat_j) > 0.0006 or abs(lon_i - lon_j) > 0.0007:
                    continue
                dist = haversine_m(lat_i, lon_i, lat_j, lon_j)
                if dist > distance_m:
                    continue

                if op_id_i and op_id_i == recs[j]["operator_id"]:
                    op_sim = 100.0
                else:
                    op_sim = float(fuzz.token_sort_ratio(op_i, op_norms[j]))
                if op_sim < OPERATOR_FUZZY_MIN:
                    continue

                loc_j = loc_norms[j]
                if not loc_i and not loc_j:
                    loc_sim = 100.0
                elif not loc_i or not loc_j:
                    loc_sim = 100.0 if dist <= 5.0 else 50.0
                elif dist <= 2.0 and op_sim >= 95.0:
                    # Same physical point (<2m) & same canonical operator -> same station even if bay text differs
                    loc_sim = max(float(fuzz.token_set_ratio(loc_i, loc_j)), LOCATION_FUZZY_MIN)
                else:
                    loc_sim = float(fuzz.token_set_ratio(loc_i, loc_j))

                if loc_sim < LOCATION_FUZZY_MIN:
                    continue

                uf.union(i, j)
                pair_logs[(i, j)] = {
                    "ref_a": recs[i]["source_record_ref"],
                    "ref_b": recs[j]["source_record_ref"],
                    "distance_m": round(dist, 2),
                    "operator_sim": round(op_sim, 2),
                    "location_sim": round(loc_sim, 2),
                }

    clusters: dict[int, list[int]] = {}
    for i in range(n):
        clusters.setdefault(uf.find(i), []).append(i)

    deduped_stations: list[DedupeStation] = []
    audit_rows: list[dict[str, Any]] = []
    total_units = 0
    merges_count = 0

    for _root_idx, member_idxs in clusters.items():
        # Deterministic representative: lowest row_number (already sorted) with non-empty address if tied
        member_idxs_sorted = sorted(
            member_idxs,
            key=lambda idx: (
                0 if recs[idx]["address_text"] else 1,
                0 if recs[idx]["district_id"] else 1,
                int(recs[idx]["row_number"]),
            ),
        )
        rep = recs[member_idxs_sorted[0]]
        rep_lat = round(float(rep["latitude"]), 5)
        rep_lon = round(float(rep["longitude"]), 5)
        op_canon = str(rep["operator_canonical"])
        station_id = deterministic_station_id(rep_lat, rep_lon, op_canon)

        # Union of distinct charger units (no double-counting identical unit specs from same source)
        unit_seen: set[tuple[Any, ...]] = set()
        units: list[DedupeUnit] = []
        member_refs: list[str] = []

        for idx in member_idxs:
            m = recs[idx]
            member_refs.append(str(m["source_record_ref"]))
            raw_rating_combined = str(
                m["raw_text_connector_rating"] or m["raw_text_charger_rating"] or ""
            )
            unit_sig = (
                m["connector_type"],
                m["charger_rating_kw"],
                m["connector_rating_kw"],
                int(m["connector_count"]),
                m["raw_text_charger_type"],
                raw_rating_combined,
            )
            if unit_sig not in unit_seen:
                unit_seen.add(unit_sig)
                uid = deterministic_unit_id(
                    station_id,
                    m["connector_type"],
                    m["charger_rating_kw"],
                    m["connector_rating_kw"],
                    int(m["connector_count"]),
                    m["raw_text_charger_type"],
                    raw_rating_combined,
                )
                units.append(
                    DedupeUnit(
                        unit_id=uid,
                        connector_type=m["connector_type"],
                        charger_rating_kw=m["charger_rating_kw"],
                        connector_rating_kw=m["connector_rating_kw"],
                        connector_count=int(m["connector_count"]),
                        raw_text_charger_type=m["raw_text_charger_type"],
                        raw_text_rating=raw_rating_combined,
                    )
                )

        total_units += len(units)
        deduped_stations.append(
            DedupeStation(
                station_id=station_id,
                operator_id=str(rep["operator_id"]),
                operator_canonical=op_canon,
                name=str(rep["station_name"]),
                address_text=str(rep["address_text"] or ""),
                city_village=str(rep["city_village"] or ""),
                state_id=str(rep["state_id"]) if rep["state_id"] else None,
                district_id=str(rep["district_id"]) if rep["district_id"] else None,
                latitude=float(rep["latitude"]),
                longitude=float(rep["longitude"]),
                geocode_quality=str(rep["geocode_quality"] or "unknown"),
                source=source_name,
                member_refs=member_refs,
                units=units,
            )
        )

        if len(member_idxs) > 1:
            merges_count += len(member_idxs) - 1
            member_set = set(member_idxs)
            cluster_pairs = [
                score for (a, b), score in pair_logs.items() if a in member_set and b in member_set
            ]
            audit_rows.append(
                {
                    "batch_id": str(batch_id),
                    "cluster_id": station_id,
                    "representative_ref": str(rep["source_record_ref"]),
                    "member_row_refs": json.dumps(member_refs),
                    "member_count": len(member_refs),
                    "pair_scores": json.dumps(cluster_pairs[:25]),
                }
            )

    with eng.begin() as conn:
        conn.execute(
            text("DELETE FROM staging.dedupe_audit WHERE batch_id = :bid;"),
            {"bid": str(batch_id)},
        )
        if audit_rows:
            conn.execute(
                text(
                    """
                    INSERT INTO staging.dedupe_audit (
                        batch_id, cluster_id, representative_ref,
                        member_row_refs, member_count, pair_scores
                    )
                    VALUES (
                        :batch_id, :cluster_id, :representative_ref,
                        CAST(:member_row_refs AS jsonb), :member_count, CAST(:pair_scores AS jsonb)
                    );
                    """
                ),
                audit_rows,
            )

    return DedupeResult(
        batch_id=batch_id,
        stations_before=n,
        stations_after=len(deduped_stations),
        merges_count=merges_count,
        charger_units_total=total_units,
        stations=deduped_stations,
    )
