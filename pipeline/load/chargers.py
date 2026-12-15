"""Step 6: Idempotent UPSERT load of deduplicated stations & units into core.*."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from db.connection import get_engine
from pipeline.dedupe.chargers import (
    DEDUPE_DISTANCE_M,
    DedupeResult,
    DedupeUnit,
    deterministic_unit_id,
    haversine_m,
)


@dataclass(frozen=True)
class LoadResult:
    stations_upserted: int
    units_loaded: int
    source_links_upserted: int
    stations_marked_missing: int


def apply_missing_station_refresh(
    conn: Connection,
    seen_station_ids: list[str],
    *,
    source_name: str,
) -> int:
    """Increment missed_refreshes for stations of `source_name` absent from `seen_station_ids`.

    Phase 6 rules:
    - Never delete rows.
    - 1-2 misses -> keep current non-completed_new status ('active').
    - 3-5 misses -> 'potentially_inactive'.
    - >= 6 misses -> 'inactive'.
    - Stations created by nodal officers (source = 'nodal_officer') are exempt until verified by a later source.
    """
    res = conn.execute(
        text(
            """
            UPDATE core.stations
            SET missed_refreshes = missed_refreshes + 1,
                status = CASE
                    WHEN missed_refreshes + 1 >= 6 THEN 'inactive'
                    WHEN missed_refreshes + 1 >= 3 THEN 'potentially_inactive'
                    ELSE 'active'
                END
            WHERE source = :source
              AND source != 'nodal_officer'
              AND status != 'completed_new'
              AND NOT (station_id = ANY(:sids));
            """
        ),
        {"source": source_name, "sids": seen_station_ids},
    )
    return int(res.rowcount or 0)


def _merge_clusters_by_station_id(cluster_list: list[Any]) -> list[Any]:
    merged: dict[str, Any] = {}
    for st in cluster_list:
        if st.station_id not in merged:
            merged[st.station_id] = st
        else:
            existing = merged[st.station_id]
            existing.member_refs.extend(st.member_refs)
            seen_uids = {u.unit_id for u in existing.units}
            for u in st.units:
                if u.unit_id not in seen_uids:
                    existing.units.append(u)
                    seen_uids.add(u.unit_id)
    return list(merged.values())


def load_chargers_to_core(
    dedupe_res: DedupeResult,
    *,
    source_name: str = "chargers_csv",
    mark_missing_from_source: bool = True,
    engine: Engine | None = None,
) -> LoadResult:
    """Load deduplicated stations, charger units (replaced per station+source), and source links."""
    eng = engine or get_engine()
    stations = dedupe_res.stations
    if not stations:
        return LoadResult(
            stations_upserted=0,
            units_loaded=0,
            source_links_upserted=0,
            stations_marked_missing=0,
        )

    # Guard against distinct clusters hashing to same rounded 5-dec station_id in same batch
    final_stations = _merge_clusters_by_station_id(stations)

    # Phase 8 Task 4: merge incoming stations within <=50m of an existing nodal_officer / completed_new record
    nodal_merges: list[dict[str, Any]] = []
    with eng.connect() as conn:
        nodal_rows = conn.execute(
            text(
                """
                SELECT station_id,
                       ST_Y(geom::geometry) AS lat,
                       ST_X(geom::geometry) AS lon
                FROM core.stations
                WHERE source = 'nodal_officer' OR status = 'completed_new';
                """
            )
        ).fetchall()

    if nodal_rows:
        nodal_pts = [(str(r[0]), float(r[1]), float(r[2])) for r in nodal_rows]
        rekeyed: list[Any] = []
        for s in final_stations:
            matched_sid: str | None = None
            matched_dist = DEDUPE_DISTANCE_M + 1.0
            for n_sid, n_lat, n_lon in nodal_pts:
                if abs(s.latitude - n_lat) > 0.0006 or abs(s.longitude - n_lon) > 0.0007:
                    continue
                d_m = haversine_m(s.latitude, s.longitude, n_lat, n_lon)
                if d_m <= DEDUPE_DISTANCE_M and d_m < matched_dist:
                    matched_dist = d_m
                    matched_sid = n_sid
            if matched_sid is not None and matched_sid != s.station_id:
                old_sid = s.station_id
                s.station_id = matched_sid
                s.units = [
                    DedupeUnit(
                        unit_id=deterministic_unit_id(
                            matched_sid,
                            u.connector_type,
                            u.charger_rating_kw,
                            u.connector_rating_kw,
                            u.connector_count,
                            u.raw_text_charger_type,
                            u.raw_text_rating,
                        ),
                        connector_type=u.connector_type,
                        charger_rating_kw=u.charger_rating_kw,
                        connector_rating_kw=u.connector_rating_kw,
                        connector_count=u.connector_count,
                        raw_text_charger_type=u.raw_text_charger_type,
                        raw_text_rating=u.raw_text_rating,
                    )
                    for u in s.units
                ]
                nodal_merges.append(
                    {
                        "batch_id": str(dedupe_res.batch_id),
                        "cluster_id": matched_sid,
                        "representative_ref": s.member_refs[0] if s.member_refs else old_sid,
                        "member_row_refs": json.dumps(s.member_refs),
                        "member_count": len(s.member_refs) + 1,
                        "pair_scores": json.dumps(
                            [
                                {
                                    "merged_into": "nodal_officer",
                                    "nodal_station_id": matched_sid,
                                    "incoming_hash_id": old_sid,
                                    "distance_m": round(matched_dist, 2),
                                }
                            ]
                        ),
                    }
                )
            rekeyed.append(s)
        final_stations = _merge_clusters_by_station_id(rekeyed)

    station_ids = [s.station_id for s in final_stations]

    station_rows = [
        {
            "station_id": s.station_id,
            "operator_id": s.operator_id,
            "name": s.name,
            "address_text": s.address_text,
            "city_village": s.city_village,
            "state_id": s.state_id,
            "district_id": s.district_id,
            "lat": s.latitude,
            "lon": s.longitude,
            "source": source_name,
            "geocode_quality": s.geocode_quality,
        }
        for s in final_stations
    ]

    unit_rows: list[dict[str, Any]] = []
    link_rows: list[dict[str, Any]] = []
    for s in final_stations:
        for u in s.units:
            unit_rows.append(
                {
                    "unit_id": u.unit_id,
                    "station_id": s.station_id,
                    "connector_type": u.connector_type,
                    "charger_rating_kw": u.charger_rating_kw,
                    "connector_rating_kw": u.connector_rating_kw,
                    "connector_count": u.connector_count,
                    "raw_text_charger_type": u.raw_text_charger_type,
                    "raw_text_rating": u.raw_text_rating,
                    "source": source_name,
                    "batch_id": str(dedupe_res.batch_id),
                }
            )
        for ref in s.member_refs:
            link_rows.append(
                {
                    "station_id": s.station_id,
                    "source": source_name,
                    "source_record_ref": ref,
                }
            )

    with eng.begin() as conn:
        upsert_station_sql = text(
            """
            INSERT INTO core.stations (
                station_id, operator_id, name, address_text, city_village,
                state_id, district_id, geom, source, status,
                first_seen, last_seen, missed_refreshes, geocode_quality
            )
            VALUES (
                :station_id, :operator_id, :name, :address_text, :city_village,
                :state_id, :district_id,
                ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography,
                :source, 'active',
                now(), now(), 0, :geocode_quality
            )
            ON CONFLICT (station_id) DO UPDATE
            SET operator_id = EXCLUDED.operator_id,
                name = EXCLUDED.name,
                address_text = EXCLUDED.address_text,
                city_village = EXCLUDED.city_village,
                state_id = EXCLUDED.state_id,
                district_id = EXCLUDED.district_id,
                geom = EXCLUDED.geom,
                source = EXCLUDED.source,
                status = 'active',
                last_seen = now(),
                missed_refreshes = 0,
                geocode_quality = EXCLUDED.geocode_quality;
            """
        )
        for start in range(0, len(station_rows), 2000):
            conn.execute(upsert_station_sql, station_rows[start : start + 2000])

        # Replace charger units ONLY for stations in this batch & matching source
        conn.execute(
            text(
                "DELETE FROM core.charger_units WHERE station_id = ANY(:sids) AND source = :source;"
            ),
            {"sids": station_ids, "source": source_name},
        )
        if unit_rows:
            insert_unit_sql = text(
                """
                INSERT INTO core.charger_units (
                    unit_id, station_id, connector_type, charger_rating_kw,
                    connector_rating_kw, connector_count,
                    raw_text_charger_type, raw_text_rating, source, batch_id
                )
                VALUES (
                    :unit_id, :station_id, :connector_type, :charger_rating_kw,
                    :connector_rating_kw, :connector_count,
                    :raw_text_charger_type, :raw_text_rating, :source, :batch_id
                )
                ON CONFLICT (unit_id) DO UPDATE
                SET connector_type = EXCLUDED.connector_type,
                    charger_rating_kw = EXCLUDED.charger_rating_kw,
                    connector_rating_kw = EXCLUDED.connector_rating_kw,
                    connector_count = EXCLUDED.connector_count,
                    raw_text_charger_type = EXCLUDED.raw_text_charger_type,
                    raw_text_rating = EXCLUDED.raw_text_rating,
                    source = EXCLUDED.source,
                    batch_id = EXCLUDED.batch_id;
                """
            )
            for start in range(0, len(unit_rows), 5000):
                conn.execute(insert_unit_sql, unit_rows[start : start + 5000])

        if link_rows:
            upsert_link_sql = text(
                """
                INSERT INTO core.station_source_links (
                    station_id, source, source_record_ref, first_seen, last_seen
                )
                VALUES (:station_id, :source, :source_record_ref, now(), now())
                ON CONFLICT (station_id, source, source_record_ref) DO UPDATE
                SET last_seen = now();
                """
            )
            for start in range(0, len(link_rows), 5000):
                conn.execute(upsert_link_sql, link_rows[start : start + 5000])

        if nodal_merges:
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
                nodal_merges,
            )

        marked_missing = 0
        if mark_missing_from_source:
            marked_missing = apply_missing_station_refresh(
                conn,
                station_ids,
                source_name=source_name,
            )

    return LoadResult(
        stations_upserted=len(final_stations),
        units_loaded=len(unit_rows),
        source_links_upserted=len(link_rows),
        stations_marked_missing=marked_missing,
    )
