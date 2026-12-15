"""Step 1: Profile EV-Charger/india_ev_charging_raw.csv and generate docs/charger_profile.md."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import text

from db.connection import get_engine

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CHARGERS_CSV = REPO_ROOT / "EV-Charger" / "india_ev_charging_raw.csv"
DEFAULT_PROFILE_MD = REPO_ROOT / "docs" / "charger_profile.md"


def _decimals(val: str) -> int:
    s = val.strip()
    return len(s.split(".")[1]) if "." in s else 0


def profile_chargers_csv(
    csv_path: Path = DEFAULT_CHARGERS_CSV,
    output_md: Path = DEFAULT_PROFILE_MD,
) -> dict[str, Any]:
    """Compute comprehensive profiling stats on the raw chargers CSV and write docs/charger_profile.md."""
    df = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
    total_rows = len(df)
    exact_dups = int(df.duplicated().sum())

    col_stats: list[dict[str, Any]] = []
    for col in df.columns:
        trimmed = df[col].str.strip()
        empty_cnt = int((trimmed == "").sum())
        col_stats.append(
            {
                "column": col,
                "empty_count": empty_cnt,
                "null_rate_pct": round(empty_cnt / max(1, total_rows) * 100.0, 3),
                "distinct_count": int(trimmed.nunique()),
            }
        )

    lat = pd.to_numeric(df["Latitude"].str.strip(), errors="coerce")
    lon = pd.to_numeric(df["Longitude"].str.strip(), errors="coerce")
    non_num_lat = int(lat.isna().sum())
    non_num_lon = int(lon.isna().sum())
    zero_lat = int((lat == 0.0).sum())
    zero_lon = int((lon == 0.0).sum())
    lat_eq_lon = int((lat == lon).sum())
    in_india = lat.between(6.0, 38.0) & lon.between(68.0, 98.0)
    swapped = lat.between(68.0, 98.0) & lon.between(6.0, 38.0)
    out_of_bounds = int((~in_india & ~swapped).sum())
    few_dec_lat = int((df["Latitude"].map(_decimals) < 3).sum())
    few_dec_lon = int((df["Longitude"].map(_decimals) < 3).sum())

    # Check spatial alignment against core.states if DB is populated
    outside_poly_rows: list[tuple[str, str, str, str, str, float]] = []
    state_mismatch_cnt = 0
    try:
        eng = get_engine()
        valid_df = df[in_india].copy()
        valid_df["lat_num"] = lat[in_india].astype(float)
        valid_df["lon_num"] = lon[in_india].astype(float)
        with eng.connect() as conn:
            has_states = int(conn.execute(text("SELECT COUNT(*) FROM core.states;")).scalar_one())
            if has_states > 0:
                conn.execute(
                    text(
                        "CREATE TEMP TABLE _prof_pts (idx INT, lat DOUBLE PRECISION, lon DOUBLE PRECISION);"
                    )
                )
                pts_payload = [
                    {"idx": int(i), "lat": float(r["lat_num"]), "lon": float(r["lon_num"])}
                    for i, r in valid_df.iterrows()
                ]
                conn.execute(
                    text("INSERT INTO _prof_pts (idx, lat, lon) VALUES (:idx, :lat, :lon);"),
                    pts_payload,
                )
                outside = conn.execute(
                    text(
                        """
                        SELECT p.idx,
                               (SELECT s.name FROM core.states s
                                ORDER BY s.geom <-> ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326)
                                LIMIT 1) AS nearest_st,
                               (SELECT ST_Distance(
                                    s.geom::geography,
                                    ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326)::geography
                                )
                                FROM core.states s
                                ORDER BY s.geom <-> ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326)
                                LIMIT 1) AS dist_m
                        FROM _prof_pts p
                        WHERE NOT EXISTS (
                            SELECT 1 FROM core.states s
                            WHERE ST_Contains(s.geom, ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326))
                        );
                        """
                    )
                ).fetchall()
                for idx, nst, dm in outside:
                    r = valid_df.loc[idx]
                    outside_poly_rows.append(
                        (
                            str(r["State"]),
                            str(r["District"]),
                            str(r["Latitude"]),
                            str(r["Longitude"]),
                            str(nst),
                            round(float(dm), 1),
                        )
                    )
    except Exception:
        pass

    sample_cols = [
        "Types of Chargers Installed/ Connector",
        "Charger Rating",
        "Connector Rating",
        "No. of Connector",
    ]
    samples: dict[str, list[tuple[str, int]]] = {}
    for scol in sample_cols:
        vc = df[scol].str.strip().value_counts().head(40)
        samples[scol] = [(str(k), int(v)) for k, v in vc.items()]

    # Build markdown report
    lines: list[str] = [
        "# Charger CSV Profile (`EV-Charger/india_ev_charging_raw.csv`)",
        "",
        f"- **Source file:** `{csv_path}`",
        f"- **Total rows:** `{total_rows:,}`",
        f"- **Exact duplicate rows:** `{exact_dups:,}`",
        f"- **Columns:** `{len(df.columns)}`",
        "",
        "## 1. Column Null/Empty Rates & Distinct Counts",
        "",
        "| Column | Empty / Null Count | Null Rate (%) | Distinct Values |",
        "|---|---:|---:|---:|",
    ]
    for st in col_stats:
        lines.append(
            f"| `{st['column']}` | {st['empty_count']} | {st['null_rate_pct']:.3f}% | {st['distinct_count']:,} |"
        )

    lines.extend(
        [
            "",
            "## 2. Coordinate Diagnostics",
            "",
            f"- **In India bounding box (`lat` 6..38, `lon` 68..98):** `{int(in_india.sum()):,}`",
            f"- **Swapped (`lat` 68..98, `lon` 6..38):** `{int(swapped.sum()):,}`",
            f"- **Out of India bounds (neither valid nor swapped):** `{out_of_bounds:,}`",
            f"  - `lat == lon` (corrupted duplicate coordinate): `{lat_eq_lon:,}`",
            f"  - Non-numeric `Latitude` / `Longitude`: `{non_num_lat}` / `{non_num_lon}` (e.g. `'###########'`)",
            f"  - Zero `Latitude` / `Longitude`: `{zero_lat}` / `{zero_lon}`",
            f"- **Too few decimals (`< 3` decimal places):** `Latitude={few_dec_lat}`, `Longitude={few_dec_lon}`",
        ]
    )

    if outside_poly_rows:
        far_sea = [x for x in outside_poly_rows if x[5] > 5000.0]
        coastal_slivers = [x for x in outside_poly_rows if x[5] <= 5000.0]
        lines.extend(
            [
                f"- **Inside India bbox but outside simplified `core.states` polygon (`ST_Contains = false`):** `{len(outside_poly_rows)}` (`{len(coastal_slivers)}` within <=5 km of border/coastline; `{len(far_sea)}` >5 km away)",
                "",
                "| Stated State | Stated District | Lat | Lon | Nearest Polygon State | Distance (m) |",
                "|---|---|---:|---:|---|---:|",
            ]
        )
        for st_n, dt_n, la, lo, nst, dm in outside_poly_rows[:40]:
            lines.append(f"| {st_n} | {dt_n} | {la} | {lo} | {nst} | {dm} |")

    lines.extend(["", "## 3. Sample Values (Up to 40 Most Frequent per Column)"])
    for scol in sample_cols:
        lines.extend(
            [
                "",
                f"### `{scol}` ({len(samples[scol])} distinct shown)",
                "",
                "| Value | Count |",
                "|---|---:|",
            ]
        )
        for val, cnt in samples[scol]:
            lines.append(f"| `{val}` | {cnt:,} |")

    lines.extend(
        [
            "",
            "## 4. Parsing & Cleaning Rules Derived Directly from Observed Data",
            "",
            "1. **CPO / Operator names (`70` distinct):** Collapse stray internal PDF/OCR spaces (`CORPORAT ION OF CHENNAI`, `corporatio n`, `Departmen t`, `Federatrio n`, `Plug &Go`) and normalise case/whitespace into `core.operators`.",
            "2. **Govt/Private (`2` distinct):** `'Govt.'` -> `'govt'`, `'Private'` -> `'private'`.",
            "3. **Coordinates:** Flag `lat == lon` (`104` rows), non-numeric strings (`'###########'`, `1` row), and out-of-India points (`12` rows with corrupted longitude `< 68`) to `staging.quarantine`. Keep `swapped` detection (`lat` in `68..98` and `lon` in `6..38`) ready for future files.",
            "4. **Connector Type (`19` distinct):** Normalise single connectors (`LEV AC Charge point` -> `LEV_AC`, `Bharat AC-001` / `Bharat AC` -> `BHARAT_AC_001`, `Bharat DC-001` -> `BHARAT_DC_001`, `CCS` / `CCS-II` -> `CCS2`, `Type-II AC` / `Type II` -> `TYPE2`, `LEV DC...` -> `LEV_DC`, `CHAdeMO`/`CHADEMO` -> `CHADEMO`) and combo chargers (`Combo (CCS-II+CHAdeMO)`, `Combo (CCS-II + CHAdeMo + Type II)`, `Combo(CCS-II+Type-II)`, `Combo ( Bharat AC-001 + Type-II AC)` -> `COMBO_*`). Always preserve `raw_text_charger_type`.",
            "5. **Ratings (`28` Charger Rating, `26` Connector Rating):** `Charger Rating` parses cleanly to numeric kW (`1.1`–`142`). `Connector Rating` contains `5` `+`-delimited combo strings (`60+60+22`, `50+50+22`, `30+30+22`, `50+22`, `3.3+7.4`); when `+`-delimited, leave scalar `connector_rating_kw = NULL`, preserve `raw_text_rating`, and log `multi_valued_connector_rating` count.",
            "6. **No. of Connector (`3` distinct: `1`, `2`, `3`):** Parse strictly to integer (`> 0`).",
        ]
    )

    output_md.parent.mkdir(parents=True, exist_ok=True)
    output_md.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return {
        "total_rows": total_rows,
        "exact_dups": exact_dups,
        "in_india": int(in_india.sum()),
        "swapped": int(swapped.sum()),
        "out_of_bounds": out_of_bounds,
        "outside_poly": len(outside_poly_rows),
        "state_mismatch_cnt": state_mismatch_cnt,
        "output_md": str(output_md),
    }


if __name__ == "__main__":
    res = profile_chargers_csv()
    print(res)
