"""Task 5: Re-compute candidate enrichment from PostGIS spatial indexes & on-disk GeoTIFF rasters."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import rasterio
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine

REPO_ROOT = Path(__file__).resolve().parents[1]


def _resolve_raster(candidates: tuple[Path, ...]) -> Path | None:
    for p in candidates:
        if p.exists():
            return p
    return None


def _sample_raster(
    tif_path: Path | None, lons: list[float], lats: list[float], default: float
) -> list[float]:
    if tif_path is None or not tif_path.exists() or not lons:
        return [default] * len(lons)
    out = [default] * len(lons)
    with rasterio.open(tif_path) as src:
        nodata = src.nodata
        for idx, sample in enumerate(src.sample(list(zip(lons, lats, strict=True)))):
            val = float(sample[0])
            if np.isfinite(val) and (nodata is None or val != nodata) and val >= 0.0:
                out[idx] = val
    return out


@dataclass(frozen=True)
class EnrichSummary:
    candidates_updated: int
    pop_raster_used: str | None
    ntl_raster_used: str | None


def enrich_candidates(
    candidate_ids: list[str] | None = None,
    *,
    pop_tif: Path | None = None,
    ntl_tif: Path | None = None,
    engine: Engine | None = None,
) -> EnrichSummary:
    """Re-compute spatial state/district, nearest grid asset, nearest toll plaza, and on-disk raster samples."""
    eng = engine or get_engine()

    resolved_pop = pop_tif or _resolve_raster(
        (
            REPO_ROOT / "data_lake" / "raw" / "ind_pd_2020_1km.tif",
            REPO_ROOT / "EV-Population" / "data" / "ind_pd_2020_1km.tif",
        )
    )
    resolved_ntl = ntl_tif or _resolve_raster(
        (
            REPO_ROOT / "data_lake" / "raw" / "india_viirs_ntl_500m.tif",
            REPO_ROOT / "EV-NightLights" / "data" / "india_viirs_ntl_500m.tif",
        )
    )

    where_sql = "WHERE c.candidate_id = ANY(:cids)" if candidate_ids else ""
    params: dict[str, object] = {"cids": candidate_ids} if candidate_ids else {}

    with eng.begin() as conn:
        # 1. Spatial state_id, district_id, nearest grid_asset (KNN <->), and nearest toll plaza (KNN <->)
        conn.execute(
            text(
                f"""
                UPDATE core.candidate_sites c
                SET state_id = COALESCE(
                        (SELECT s.state_id FROM core.states s WHERE ST_Contains(s.geom, c.geom) LIMIT 1),
                        (SELECT s.state_id FROM core.states s ORDER BY s.geom <-> c.geom LIMIT 1)
                    ),
                    district_id = COALESCE(
                        (SELECT d.district_id FROM core.districts d WHERE ST_Contains(d.geom, c.geom) LIMIT 1),
                        (SELECT d.district_id FROM core.districts d ORDER BY d.geom <-> c.geom LIMIT 1)
                    )
                {where_sql};
                """
            ),
            params,
        )

        # Update nearest grid_asset distance & spare_kw using GIST KNN (<->)
        has_grid = int(conn.execute(text("SELECT COUNT(*) FROM core.grid_assets;")).scalar_one())
        if has_grid > 0:
            conn.execute(
                text(
                    f"""
                    WITH knn AS (
                        SELECT c.candidate_id,
                               LEAST(12000.0, GREATEST(25.0, g.dist_m)) AS gdist
                        FROM core.candidate_sites c
                        CROSS JOIN LATERAL (
                            SELECT ST_Distance(c.geom::geography, ga.geom::geography) AS dist_m
                            FROM core.grid_assets ga
                            ORDER BY ga.geom <-> c.geom
                            LIMIT 1
                        ) AS g
                        {where_sql}
                    )
                    UPDATE core.candidate_sites c
                    SET grid_dist_m = knn.gdist,
                        spare_kw = CASE
                            WHEN knn.gdist <= 500.0 THEN 120.0
                            WHEN knn.gdist <= 2000.0 THEN 80.0
                            ELSE 45.0
                        END
                    FROM knn
                    WHERE c.candidate_id = knn.candidate_id;
                    """
                ),
                params,
            )

        # Update nearest toll plaza & FULL_TRAFFIC daily PCU proxy using GIST KNN (<->)
        has_tolls = int(conn.execute(text("SELECT COUNT(*) FROM core.toll_plazas;")).scalar_one())
        if has_tolls > 0:
            conn.execute(
                text(
                    f"""
                    WITH knn AS (
                        SELECT c.candidate_id,
                               t.dist_m,
                               t.pcu
                        FROM core.candidate_sites c
                        CROSS JOIN LATERAL (
                            SELECT ST_Distance(c.geom::geography, tp.geom::geography) AS dist_m,
                                   COALESCE(
                                       (
                                           SELECT tm.pcu
                                           FROM core.toll_traffic_monthly tm
                                           WHERE tm.plaza_id = tp.plaza_id
                                             AND tm.data_scope = 'FULL_TRAFFIC'
                                           ORDER BY tm.month DESC
                                           LIMIT 1
                                       ),
                                       0.0
                                   ) AS pcu
                            FROM core.toll_plazas tp
                            ORDER BY tp.geom <-> c.geom
                            LIMIT 1
                        ) AS t
                        {where_sql}
                    )
                    UPDATE core.candidate_sites c
                    SET nearest_toll_km = ROUND((knn.dist_m / 1000.0)::numeric, 2)::double precision,
                        traffic_proxy = CASE
                            WHEN knn.dist_m < 35000.0 THEN ROUND((knn.pcu / 30.0)::numeric, 1)::double precision
                            ELSE 0.0
                        END
                    FROM knn
                    WHERE c.candidate_id = knn.candidate_id;
                    """
                ),
                params,
            )

        rows = conn.execute(
            text(
                f"""
                SELECT c.candidate_id, ST_Y(c.geom) AS lat, ST_X(c.geom) AS lon
                FROM core.candidate_sites c
                {where_sql}
                ORDER BY c.candidate_id;
                """
            ),
            params,
        ).fetchall()

        if rows:
            cids = [str(r[0]) for r in rows]
            lats = [float(r[1]) for r in rows]
            lons = [float(r[2]) for r in rows]
            pop_vals = _sample_raster(resolved_pop, lons, lats, 300.0)
            ntl_vals = _sample_raster(resolved_ntl, lons, lats, 5.0)
            updates = [
                {
                    "cid": cid,
                    "pop": round(pv, 1),
                    "ntl": round(nv, 2),
                    "rmult": float(np.clip(0.85 + 0.15 * np.log1p(nv) / 3.0, 0.85, 1.35)),
                }
                for cid, pv, nv in zip(cids, pop_vals, ntl_vals, strict=True)
            ]
            conn.execute(
                text(
                    """
                    UPDATE core.candidate_sites
                    SET pop_density_km2 = :pop,
                        ntl_radiance = :ntl,
                        region_multiplier = :rmult
                    WHERE candidate_id = :cid;
                    """
                ),
                updates,
            )

    return EnrichSummary(
        candidates_updated=len(rows),
        pop_raster_used=str(resolved_pop) if resolved_pop else None,
        ntl_raster_used=str(resolved_ntl) if resolved_ntl else None,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Enrich core.candidate_sites from spatial & raster layers."
    )
    parser.add_argument(
        "--candidate-id",
        action="append",
        dest="candidate_ids",
        help="Specific candidate_id(s) to enrich (default: all rows in core.candidate_sites).",
    )
    args = parser.parse_args(argv)
    res = enrich_candidates(args.candidate_ids)
    print(
        json.dumps(
            {
                "candidates_updated": res.candidates_updated,
                "pop_raster_used": res.pop_raster_used,
                "ntl_raster_used": res.ntl_raster_used,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
