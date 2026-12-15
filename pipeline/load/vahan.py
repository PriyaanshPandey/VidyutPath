"""Tasks 2-6: Load VAHAN tables into core.* and emit reconciliation reports."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine
from db.seeds.seed_vehicle_class_map import seed_vehicle_class_map
from pipeline.extract.vahan import F3_COL_MAP, VahanFileExtractResult
from pipeline.transform.admin_resolver import resolve_district, resolve_state
from pipeline.transform.vahan import STATE_CLASS_CODES, normalise_rto_code

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RECON_MD = REPO_ROOT / "docs" / "ev_reconciliation.md"


def deterministic_rto_id(state_id: str, rto_code: str) -> str:
    """Stable deterministic primary key for core.rto keyed by (state_id, rto_code)."""
    key = f"{state_id}|{rto_code.strip().upper()}"
    return f"RTO_{hashlib.sha256(key.encode('utf-8')).hexdigest()[:20]}"


@dataclass(frozen=True)
class VahanLoadSummary:
    rtos_total: int
    rtos_mapped_to_district: int
    rtos_unmapped_null: int
    rtos_by_confidence: dict[str, int]
    yearly_rows_loaded: int
    category_rows_loaded: int
    state_class_rows_loaded: int
    reconciliation_run_id: uuid.UUID
    reconciliation_md_path: Path


def load_vahan_to_core(
    extracts: dict[str, VahanFileExtractResult],
    *,
    engine: Engine | None = None,
) -> tuple[VahanLoadSummary, dict[str, Any]]:
    """Build core.rto, load yearly/category/state-class registrations, and run reconciliation."""
    eng = engine or get_engine()
    seed_vehicle_class_map(eng)

    with eng.connect() as conn:
        y_rows = conn.execute(
            text(
                """
                SELECT DISTINCT state_norm, rto_code, rto_name
                FROM staging.vahan_rto_yearly
                WHERE batch_id = :bid;
                """
            ),
            {"bid": str(extracts["F1"].batch_id)},
        ).fetchall()
        m_rows = conn.execute(
            text(
                """
                SELECT DISTINCT state_norm, rto_code, rto_name
                FROM staging.vahan_rto_master
                WHERE batch_id = :bid;
                """
            ),
            {"bid": str(extracts["F2"].batch_id)},
        ).fetchall()
        map_rows = conn.execute(
            text(
                """
                SELECT state_norm, rto_code, rto_name, district_norm, mapping_confidence
                FROM staging.vahan_rto_district_map
                WHERE batch_id = :bid;
                """
            ),
            {"bid": str(extracts["F4"].batch_id)},
        ).fetchall()

    # Combine unique (state_id, rto_code) from F2 + F1 + F4
    rto_names: dict[tuple[str, str], str] = {}
    for sid, rcode, rname in list(y_rows) + list(m_rows):
        rto_names[(str(sid), str(rcode))] = str(rname)

    map_lookup: dict[tuple[str, str], tuple[str, str | None, str]] = {}
    for sid, rcode, rname, dnorm, conf in map_rows:
        key = (str(sid), str(rcode))
        rto_names.setdefault(key, str(rname))
        map_lookup[key] = (
            str(rname),
            str(dnorm) if dnorm else None,
            str(conf or "low").lower(),
        )

    # Resolve confident district mappings (low confidence or missing -> NULL, never guessed!)
    dist_cache: dict[tuple[str, str], str | None] = {}
    rto_records: list[dict[str, Any]] = []
    mapped_cnt = 0
    unmapped_cnt = 0
    conf_counts: dict[str, int] = {}

    for sid, rcode in sorted(rto_names.keys()):
        rname = rto_names[(sid, rcode)]
        map_entry = map_lookup.get((sid, rcode))
        if map_entry is None:
            conf = "unmapped"
            dnorm = None
        else:
            _, dnorm, conf = map_entry

        conf_counts[conf] = conf_counts.get(conf, 0) + 1

        did: str | None = None
        if conf in {"high", "medium"} and dnorm:
            ckey = (sid, dnorm)
            if ckey not in dist_cache:
                resolved_did, _, _ = resolve_district(dnorm, sid, engine=eng)
                dist_cache[ckey] = resolved_did
            did = dist_cache[ckey]

        if did is not None:
            mapped_cnt += 1
        else:
            unmapped_cnt += 1

        rto_records.append(
            {
                "rto_id": deterministic_rto_id(sid, rcode),
                "state_id": sid,
                "rto_code": rcode,
                "rto_name": rname,
                "district_id": did,
                "mapping_confidence": conf,
            }
        )

    with eng.begin() as conn:
        if rto_records:
            conn.execute(
                text(
                    """
                    INSERT INTO core.rto (
                        rto_id, state_id, rto_code, rto_name, district_id, mapping_confidence
                    )
                    VALUES (
                        :rto_id, :state_id, :rto_code, :rto_name, :district_id, :mapping_confidence
                    )
                    ON CONFLICT (state_id, rto_code) DO UPDATE
                    SET rto_name = EXCLUDED.rto_name,
                        district_id = EXCLUDED.district_id,
                        mapping_confidence = EXCLUDED.mapping_confidence;
                    """
                ),
                rto_records,
            )

        # Yearly registrations from F1
        y_res = conn.execute(
            text(
                """
                INSERT INTO core.ev_registrations_yearly (
                    rto_id, year, bov_count, as_of_date, is_partial
                )
                SELECT
                    r.rto_id,
                    s.year,
                    s.bov_count,
                    COALESCE(s.as_of_date, CURRENT_DATE),
                    s.is_partial
                FROM staging.vahan_rto_yearly s
                JOIN core.rto r
                  ON r.state_id = s.state_norm AND r.rto_code = s.rto_code
                WHERE s.batch_id = :bid AND s.validation_status = 'valid'
                ON CONFLICT (rto_id, year, as_of_date) DO UPDATE
                SET bov_count = EXCLUDED.bov_count,
                    is_partial = EXCLUDED.is_partial;
                """
            ),
            {"bid": str(extracts["F1"].batch_id)},
        )
        yearly_loaded = int(y_res.rowcount or 0)

        # Category registrations from F2
        c_res = conn.execute(
            text(
                """
                INSERT INTO core.ev_registrations_by_category (
                    rto_id, category, count, as_of_date
                )
                SELECT
                    r.rto_id,
                    s.category,
                    s.bov_count,
                    COALESCE(s.as_of_date, CURRENT_DATE)
                FROM staging.vahan_rto_master s
                JOIN core.rto r
                  ON r.state_id = s.state_norm AND r.rto_code = s.rto_code
                WHERE s.batch_id = :bid AND s.validation_status = 'valid'
                ON CONFLICT (rto_id, category, as_of_date) DO UPDATE
                SET count = EXCLUDED.count;
                """
            ),
            {"bid": str(extracts["F2"].batch_id)},
        )
        category_loaded = int(c_res.rowcount or 0)

        # State-class registrations from F3
        sc_res = conn.execute(
            text(
                """
                INSERT INTO core.ev_registrations_state_class (
                    state_id, vehicle_class_code, count, as_of_date
                )
                SELECT
                    s.state_norm,
                    s.vehicle_class_code,
                    s.bov_count,
                    COALESCE(s.as_of_date, CURRENT_DATE)
                FROM staging.vahan_state_class s
                WHERE s.batch_id = :bid AND s.validation_status = 'valid'
                ON CONFLICT (state_id, vehicle_class_code, as_of_date) DO UPDATE
                SET count = EXCLUDED.count;
                """
            ),
            {"bid": str(extracts["F3"].batch_id)},
        )
        state_class_loaded = int(sc_res.rowcount or 0)

    recon_run_id, recon_report = run_vahan_reconciliation(
        extracts,
        rto_stats={
            "rtos_total": len(rto_records),
            "rtos_mapped_to_district": mapped_cnt,
            "rtos_unmapped_null": unmapped_cnt,
            "rtos_by_confidence": conf_counts,
        },
        engine=eng,
    )

    summary = VahanLoadSummary(
        rtos_total=len(rto_records),
        rtos_mapped_to_district=mapped_cnt,
        rtos_unmapped_null=unmapped_cnt,
        rtos_by_confidence=conf_counts,
        yearly_rows_loaded=yearly_loaded,
        category_rows_loaded=category_loaded,
        state_class_rows_loaded=state_class_loaded,
        reconciliation_run_id=recon_run_id,
        reconciliation_md_path=DEFAULT_RECON_MD,
    )
    return summary, recon_report


def run_vahan_reconciliation(
    extracts: dict[str, VahanFileExtractResult],
    *,
    rto_stats: dict[str, Any] | None = None,
    output_md: Path = DEFAULT_RECON_MD,
    engine: Engine | None = None,
) -> tuple[uuid.UUID, dict[str, Any]]:
    """Run all 4 VAHAN reconciliation checks and write to core.data_quality_runs + docs/ev_reconciliation.md."""
    eng = engine or get_engine()
    run_id = uuid.uuid4()

    with eng.connect() as conn:
        f1_df = pd.read_sql(
            text("SELECT * FROM raw.vahan_rto_yearly WHERE batch_id = :bid;"),
            conn,
            params={"bid": str(extracts["F1"].batch_id)},
        )
        f2_df = pd.read_sql(
            text("SELECT * FROM raw.vahan_rto_master WHERE batch_id = :bid;"),
            conn,
            params={"bid": str(extracts["F2"].batch_id)},
        )
        f3_df = pd.read_sql(
            text("SELECT * FROM raw.vahan_state_class WHERE batch_id = :bid;"),
            conn,
            params={"bid": str(extracts["F3"].batch_id)},
        )
        f4_df = pd.read_sql(
            text("SELECT * FROM raw.vahan_rto_district_map WHERE batch_id = :bid;"),
            conn,
            params={"bid": str(extracts["F4"].batch_id)},
        )
        st_names = {
            str(r[0]): str(r[1])
            for r in conn.execute(text("SELECT state_id, name FROM core.states;")).fetchall()
        }

    # Resolve states consistently
    all_raw_states = sorted(
        set(f1_df["state"].astype(str))
        | set(f2_df["state"].astype(str))
        | set(f3_df["state"].astype(str))
        | set(f4_df["state"].astype(str))
    )
    st_resolve = {s: resolve_state(s, engine=eng)[0] for s in all_raw_states}

    # 1. Per RTO in F2: two_wheeler + three_wheeler + four_wheeler + bus + others == total_bov
    f2_mismatches: list[dict[str, Any]] = []
    for _, r in f2_df.iterrows():
        parts = sum(
            int(float(str(r[c]).strip() or 0))
            for c in ("two_wheeler", "three_wheeler", "four_wheeler", "bus", "others")
        )
        tot = int(float(str(r["total_bov"]).strip() or 0))
        if parts != tot:
            f2_mismatches.append(
                {
                    "state": str(r["state"]),
                    "rto_code": normalise_rto_code(str(r["rto_code"]), str(r["rto_name"])),
                    "parts_sum": parts,
                    "total_bov": tot,
                    "diff": parts - tot,
                }
            )

    # 2. Per RTO in F1: sum(y2014..y2026) == sum_2014_2026, plus comparison to cumulative_total_bov
    y_cols = [f"y{yr}" for yr in range(2014, 2027) if f"y{yr}" in f1_df.columns]
    f1_sum_mismatches: list[dict[str, Any]] = []
    f1_pre2014_total = 0
    f1_cum_diff_rtos = 0
    for _, r in f1_df.iterrows():
        ysum = sum(int(float(str(r[c]).strip() or 0)) for c in y_cols)
        s14_26 = int(float(str(r["sum_2014_2026"]).strip() or 0))
        cum = int(float(str(r["cumulative_total_bov"]).strip() or 0))
        if ysum != s14_26:
            f1_sum_mismatches.append(
                {
                    "state": str(r["state"]),
                    "rto_code": normalise_rto_code(str(r["rto_code"]), str(r["rto_name"])),
                    "years_sum": ysum,
                    "sum_2014_2026": s14_26,
                    "diff": ysum - s14_26,
                }
            )
        if cum != s14_26:
            f1_cum_diff_rtos += 1
            f1_pre2014_total += cum - s14_26

    # 3. Per state: sum of RTO totals (F1 & F2) vs state total in F3
    f1_state_tot: dict[str, int] = {}
    f1_state_2014_2026: dict[str, int] = {}
    for _, r in f1_df.iterrows():
        sid = st_resolve.get(str(r["state"])) or str(r["state"])
        f1_state_tot[sid] = f1_state_tot.get(sid, 0) + int(
            float(str(r["cumulative_total_bov"]).strip() or 0)
        )
        f1_state_2014_2026[sid] = f1_state_2014_2026.get(sid, 0) + int(
            float(str(r["sum_2014_2026"]).strip() or 0)
        )

    f2_state_tot: dict[str, int] = {}
    for _, r in f2_df.iterrows():
        sid = st_resolve.get(str(r["state"])) or str(r["state"])
        f2_state_tot[sid] = f2_state_tot.get(sid, 0) + int(float(str(r["total_bov"]).strip() or 0))

    f3_state_tot: dict[str, int] = {}
    f3_class_sum: dict[str, int] = {}
    for _, r in f3_df.iterrows():
        sid = st_resolve.get(str(r["state"])) or str(r["state"])
        f3_state_tot[sid] = f3_state_tot.get(sid, 0) + int(float(str(r["total_bov"]).strip() or 0))
        csum = sum(int(float(str(r[F3_COL_MAP[c]]).strip() or 0)) for c in STATE_CLASS_CODES)
        f3_class_sum[sid] = f3_class_sum.get(sid, 0) + csum

    all_sids = sorted(set(f1_state_tot) | set(f2_state_tot) | set(f3_state_tot))
    state_gaps: list[dict[str, Any]] = []
    flagged_gt_5pct: list[dict[str, Any]] = []
    for sid in all_sids:
        v_f1 = f1_state_tot.get(sid, 0)
        v_f1_1426 = f1_state_2014_2026.get(sid, 0)
        v_f2 = f2_state_tot.get(sid, 0)
        v_f3 = f3_state_tot.get(sid, 0)
        v_f3_cls = f3_class_sum.get(sid, 0)

        gap_f2_f3 = v_f2 - v_f3
        gap_f1_f3 = v_f1 - v_f3
        gap_pre2014 = v_f1 - v_f1_1426
        pct_f2_f3 = (gap_f2_f3 / v_f3 * 100.0) if v_f3 > 0 else (0.0 if v_f2 == 0 else 100.0)
        pct_pre2014 = (gap_pre2014 / v_f1 * 100.0) if v_f1 > 0 else 0.0
        flagged = abs(pct_f2_f3) > 5.0
        row_obj = {
            "state_id": sid,
            "state_name": st_names.get(sid, sid),
            "f1_rto_cumulative": v_f1,
            "f1_rto_2014_2026": v_f1_1426,
            "f2_rto_total": v_f2,
            "f3_state_total": v_f3,
            "f3_class_sum": v_f3_cls,
            "gap_f2_vs_f3": gap_f2_f3,
            "gap_f1_vs_f3": gap_f1_f3,
            "gap_f2_vs_f3_pct": round(pct_f2_f3, 4),
            "pre2014_gap": gap_pre2014,
            "pre2014_gap_pct": round(pct_pre2014, 4),
            "flagged_gt_5pct": flagged,
        }
        state_gaps.append(row_obj)
        if flagged:
            flagged_gt_5pct.append(row_obj)

    worst_10_gaps = sorted(
        state_gaps,
        key=lambda x: (abs(x["gap_f2_vs_f3"]), abs(x["pre2014_gap"])),
        reverse=True,
    )[:10]

    # 4. Cross-file RTO presence
    def _rto_keys(df_in: pd.DataFrame) -> set[tuple[str, str]]:
        return {
            (
                st_resolve.get(str(r["state"])) or str(r["state"]),
                normalise_rto_code(str(r["rto_code"]), str(r["rto_name"])),
            )
            for _, r in df_in.iterrows()
        }

    k_f1, k_f2, k_f4 = _rto_keys(f1_df), _rto_keys(f2_df), _rto_keys(f4_df)
    in_f1_not_f2 = sorted(f"{s}::{c}" for s, c in (k_f1 - k_f2))
    in_f2_not_f1 = sorted(f"{s}::{c}" for s, c in (k_f2 - k_f1))
    in_f2_not_f4 = sorted(f"{s}::{c}" for s, c in (k_f2 - k_f4))
    in_f4_not_f2 = sorted(f"{s}::{c}" for s, c in (k_f4 - k_f2))
    cross_file: dict[str, Any] = {
        "f1_count": len(k_f1),
        "f2_count": len(k_f2),
        "f4_count": len(k_f4),
        "in_f1_not_f2": in_f1_not_f2,
        "in_f2_not_f1": in_f2_not_f1,
        "in_f2_not_f4": in_f2_not_f4,
        "in_f4_not_f2": in_f4_not_f2,
    }

    report: dict[str, Any] = {
        "pipeline": "vahan",
        "rto_mapping_summary": rto_stats or {},
        "check_1_f2_category_sum_vs_total": {
            "total_rtos": len(f2_df),
            "mismatch_count": len(f2_mismatches),
            "mismatches": f2_mismatches[:50],
        },
        "check_2_f1_yearly_sum": {
            "total_rtos": len(f1_df),
            "years_vs_sum_2014_2026_mismatch_count": len(f1_sum_mismatches),
            "mismatches": f1_sum_mismatches[:50],
            "rtos_where_sum_2014_2026_differs_from_cumulative": f1_cum_diff_rtos,
            "total_pre2014_bov_difference": f1_pre2014_total,
        },
        "check_3_state_totals_f1_f2_vs_f3": {
            "states_checked": len(state_gaps),
            "flagged_gt_5pct_count": len(flagged_gt_5pct),
            "flagged_gt_5pct": flagged_gt_5pct,
            "worst_10_gaps": worst_10_gaps,
            "all_states": state_gaps,
        },
        "check_4_cross_file_rto_presence": cross_file,
    }

    with eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO core.data_quality_runs (run_id, run_at, report)
                VALUES (:run_id, now(), CAST(:report AS jsonb));
                """
            ),
            {"run_id": str(run_id), "report": json.dumps(report)},
        )

    # Emit Markdown reconciliation report
    md_lines: list[str] = [
        "# VAHAN EV Registrations Reconciliation Report",
        "",
        f"- **Data Quality Run ID:** `{run_id}`",
        f"- **F1 (`ev_rto_bov_yearly.csv`):** `{len(f1_df):,}` RTO rows",
        f"- **F2 (`ev_rto_bov_master.csv`):** `{len(f2_df):,}` RTO rows",
        f"- **F3 (`ev_state_totals.csv`):** `{len(f3_df):,}` State/UT rows",
        f"- **F4 (`rto_district_mapping.csv`):** `{len(f4_df):,}` RTO mapping rows",
    ]
    if rto_stats:
        md_lines.extend(
            [
                "",
                "## 1. RTO-to-District Mapping Summary",
                f"- **Total RTOs in `core.rto`:** `{rto_stats.get('rtos_total', 0):,}`",
                f"- **Mapped to `district_id` (`high` / `medium` resolved):** `{rto_stats.get('rtos_mapped_to_district', 0):,}`",
                f"- **Unmapped (`district_id IS NULL` — low-confidence or unresolved district):** `{rto_stats.get('rtos_unmapped_null', 0):,}`",
                f"- **By confidence:** `{rto_stats.get('rtos_by_confidence', {})}`",
            ]
        )

    md_lines.extend(
        [
            "",
            "## 2. Check 1 & Check 2 — Per-RTO Internal Arithmetic",
            f"- **F2 (`two_wheeler + three_wheeler + four_wheeler + bus + others == total_bov`):** `{len(f2_mismatches)}` mismatches out of `{len(f2_df):,}` RTOs.",
            f"- **F1 (`sum(y2014..y2026) == sum_2014_2026`):** `{len(f1_sum_mismatches)}` mismatches out of `{len(f1_df):,}` RTOs.",
            f"- **F1 `cumulative_total_bov - sum_2014_2026` (pre-2014 registrations):** `{f1_pre2014_total:,}` BOVs across `{f1_cum_diff_rtos:,}` RTOs.",
            "",
            "## 3. Check 3 — State Totals (F1/F2 RTO Sum vs. F3 State Total)",
            f"- **States flagged (`|gap| > 5%` between F2 RTO sum and F3 state total):** `{len(flagged_gt_5pct)}`",
            "",
            "### Worst 10 Gaps (Ordered by `|F2 - F3|`, then `|pre-2014 gap|`)",
            "",
            "| State | F1 Cumul. | F1 2014–26 | F2 RTO Sum | F3 State Total | F2−F3 Gap | F2−F3 % | Pre-2014 (F1 Cumul − 2014–26) | Flag >5% |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---|",
        ]
    )
    for row in worst_10_gaps:
        md_lines.append(
            f"| {row['state_name']} | {row['f1_rto_cumulative']:,} | {row['f1_rto_2014_2026']:,} | "
            f"{row['f2_rto_total']:,} | {row['f3_state_total']:,} | {row['gap_f2_vs_f3']:,} | "
            f"{row['gap_f2_vs_f3_pct']:.3f}% | {row['pre2014_gap']:,} ({row['pre2014_gap_pct']:.2f}%) | "
            f"{'YES' if row['flagged_gt_5pct'] else 'no'} |"
        )

    md_lines.extend(
        [
            "",
            "### All 36 States/UTs Reconciliation Table",
            "",
            "| State | F1 Cumul. | F1 2014–26 | F2 RTO Sum | F3 State Total | F3 Class Sum | F2−F3 Gap | F2−F3 % | Flag >5% |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---|",
        ]
    )
    for row in sorted(state_gaps, key=lambda x: x["f3_state_total"], reverse=True):
        md_lines.append(
            f"| {row['state_name']} | {row['f1_rto_cumulative']:,} | {row['f1_rto_2014_2026']:,} | "
            f"{row['f2_rto_total']:,} | {row['f3_state_total']:,} | {row['f3_class_sum']:,} | "
            f"{row['gap_f2_vs_f3']:,} | {row['gap_f2_vs_f3_pct']:.3f}% | {'YES' if row['flagged_gt_5pct'] else 'no'} |"
        )

    md_lines.extend(
        [
            "",
            "## 4. Check 4 — Cross-File RTO Presence",
            f"- **RTO keys in F1:** `{cross_file['f1_count']}` | **F2:** `{cross_file['f2_count']}` | **F4:** `{cross_file['f4_count']}`",
            f"- **In F1 not F2:** `{len(in_f1_not_f2)}`",
            f"- **In F2 not F1:** `{len(in_f2_not_f1)}`",
            f"- **In F2 not F4:** `{len(in_f2_not_f4)}`",
            f"- **In F4 not F2:** `{len(in_f4_not_f2)}`",
        ]
    )

    output_md.parent.mkdir(parents=True, exist_ok=True)
    output_md.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    return run_id, report
