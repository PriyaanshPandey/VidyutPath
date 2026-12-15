"""Tender-ready Detailed Project Report (DPR) PDF generator backed strictly by PostgreSQL."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DPR_ROOT = REPO_ROOT / "data_lake" / "dprs"


def _as_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    return dict(json.loads(str(raw)))


def generate_dprs_for_allocation(
    allocation_id: str,
    *,
    dpr_root: Path = DEFAULT_DPR_ROOT,
    engine: Engine | None = None,
) -> list[dict[str, str]]:
    """Generate per-site PDF DPRs from DB tables only, save to data_lake/dprs/, and upsert app.dprs."""
    eng = engine or get_engine()

    with eng.connect() as conn:
        sites = (
            conn.execute(
                text(
                    """
                    SELECT
                        s.site_id,
                        s.allocation_id,
                        s.state_id,
                        st.name AS state_name,
                        st.code AS state_code,
                        s.district_id,
                        d.name AS district_name,
                        s.candidate_id,
                        COALESCE(s.site_name, cs.site_name, s.candidate_id, s.site_id::text) AS site_name,
                        ST_Y(s.geom) AS latitude,
                        ST_X(s.geom) AS longitude,
                        s.status,
                        s.estimated_cost_inr,
                        s.planned_config,
                        s.reasoning_scores,
                        a.approved_amount,
                        bp.fiscal_year,
                        COALESCE(cs.poi_type, c2.poi_type) AS poi_type,
                        COALESCE(cs.grid_dist_m, c2.grid_dist_m) AS grid_dist_m,
                        COALESCE(cs.spare_kw, c2.spare_kw) AS spare_kw,
                        COALESCE(cs.pop_density_km2, c2.pop_density) AS pop_density_km2,
                        COALESCE(cs.ntl_radiance, c2.nightlights) AS ntl_radiance,
                        COALESCE(cs.nearest_toll_km, c2.nearest_toll_km) AS nearest_toll_km,
                        COALESCE(cs.traffic_proxy, c2.traffic_proxy) AS traffic_proxy,
                        COALESCE(cs.bays_max, 10) AS bays_max
                    FROM app.sites s
                    JOIN app.allocations a ON a.allocation_id = s.allocation_id
                    JOIN app.budget_pools bp ON bp.pool_id = a.pool_id
                    JOIN core.states st ON st.state_id = s.state_id
                    LEFT JOIN core.districts d ON d.district_id = s.district_id
                    LEFT JOIN core.candidate_sites cs ON cs.candidate_id = s.candidate_id
                    LEFT JOIN core.candidate_sites_v2 c2
                      ON c2.candidate_id = COALESCE(s.candidate_id, s.planned_config->>'v2_candidate_id')
                    WHERE s.allocation_id = CAST(:aid AS uuid)
                    ORDER BY s.created_at, s.site_id;
                    """
                ),
                {"aid": allocation_id},
            )
            .mappings()
            .fetchall()
        )

        sources = (
            conn.execute(
                text(
                    """
                    SELECT DISTINCT ON (source_name)
                        source_name,
                        file_name,
                        row_count,
                        finished_at
                    FROM raw.ingest_batches
                    WHERE status = 'completed'
                    ORDER BY source_name, finished_at DESC NULLS LAST;
                    """
                )
            )
            .mappings()
            .fetchall()
        )

    if not sites:
        return []

    alloc_dir = dpr_root / allocation_id
    alloc_dir.mkdir(parents=True, exist_ok=True)
    styles = getSampleStyleSheet()
    title_style = styles["Heading1"]
    h2_style = styles["Heading2"]
    body_style = styles["BodyText"]
    small_style = ParagraphStyle("Small", parent=styles["BodyText"], fontSize=8, leading=10)

    generated: list[dict[str, str]] = []
    now_iso = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")

    for row in sites:
        sid = str(row["site_id"])
        pdf_path = alloc_dir / f"{sid}.pdf"
        rel_path = (
            str(pdf_path.relative_to(REPO_ROOT)).replace("\\", "/")
            if pdf_path.is_relative_to(REPO_ROOT)
            else str(pdf_path)
        )

        planned = _as_dict(row["planned_config"])
        scores = _as_dict(row["reasoning_scores"])
        units = list(planned.get("units", []))
        reasons = list(scores.get("recommendation_reasons", []))
        factors = _as_dict(scores.get("factor_scores"))
        offline_address = (
            f"{row['site_name']} ({row['poi_type'] or 'ev_site'}), "
            f"{row['district_name'] or 'District'} District, {row['state_name']}, India"
        )
        exp_demand = planned.get("expected_demand_served_kwh_day")
        exp_demand_str = f"{float(exp_demand):.1f} kWh/day" if exp_demand is not None else "Derived at district planner"
        policy_gap_cl = float(scores.get("policy_gap_closed", 0.0) or 0.0)
        pol_just_line = (
            f"Closes policy coverage gap ({policy_gap_cl:.0%}) in {row['district_name'] or row['state_name']}: "
            + ("; ".join(str(r) for r in reasons[:3]) if reasons else "Multi-criteria priority score.")
        )

        doc = SimpleDocTemplate(
            str(pdf_path),
            pagesize=A4,
            leftMargin=1.8 * cm,
            rightMargin=1.8 * cm,
            topMargin=1.6 * cm,
            bottomMargin=1.6 * cm,
        )
        story: list[Any] = [
            Paragraph("URJA-X / EV Infra Map India — Detailed Project Report (DPR)", title_style),
            Paragraph(
                f"Generated: {now_iso} | Allocation ID: {allocation_id} | Fiscal Year: {row['fiscal_year']}",
                small_style,
            ),
            Spacer(1, 10),
            Paragraph("1. Site Identification & Verified DB Coordinates", h2_style),
        ]

        id_table_data = [
            ["Field", "Database Value", "Field", "Database Value"],
            ["Site ID", sid, "Site Name", str(row["site_name"])],
            [
                "State",
                f"{row['state_name']} ({row['state_code']})",
                "District",
                str(row["district_name"] or "Unmapped"),
            ],
            [
                "GPS Latitude",
                f"{float(row['latitude']):.6f}",
                "GPS Longitude",
                f"{float(row['longitude']):.6f}",
            ],
            [
                "Candidate ID",
                str(row["candidate_id"] or "Custom"),
                "POI Type",
                str(row["poi_type"] or "N/A"),
            ],
            [
                "Offline Address",
                offline_address[:65],
                "Expected Demand",
                exp_demand_str,
            ],
            [
                "Workflow Status",
                str(row["status"]),
                "Bays Max",
                str(row["bays_max"] if row["bays_max"] is not None else "N/A"),
            ],
        ]
        id_tbl = Table(id_table_data, colWidths=[3.2 * cm, 5.5 * cm, 3.2 * cm, 5.5 * cm])
        id_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                    ("BACKGROUND", (0, 1), (0, -1), colors.HexColor("#f1f5f9")),
                    ("BACKGROUND", (2, 1), (2, -1), colors.HexColor("#f1f5f9")),
                ]
            )
        )
        story.extend([id_tbl, Spacer(1, 10)])

        story.append(Paragraph("2. Grid Proximity, Demand & Estimated Capital Cost", h2_style))
        est_cost = (
            f"INR {float(row['estimated_cost_inr']):,.2f}"
            if row["estimated_cost_inr"] is not None
            else "N/A"
        )
        grid_dist = (
            f"{float(row['grid_dist_m']):.1f} m" if row["grid_dist_m"] is not None else "N/A"
        )
        spare_kw = f"{float(row['spare_kw']):.1f} kW" if row["spare_kw"] is not None else "N/A"
        pop_d = (
            f"{float(row['pop_density_km2']):,.1f} /km2"
            if row["pop_density_km2"] is not None
            else "N/A"
        )
        ntl = f"{float(row['ntl_radiance']):.2f}" if row["ntl_radiance"] is not None else "N/A"
        toll_km = (
            f"{float(row['nearest_toll_km']):.2f} km"
            if row["nearest_toll_km"] is not None
            else "N/A"
        )
        toll_pcu = (
            f"{float(row['traffic_proxy']):,.1f} PCU/day"
            if row["traffic_proxy"] is not None
            else "N/A"
        )

        metrics_data = [
            ["Metric", "Observed / Computed Value", "Metric", "Observed / Computed Value"],
            [
                "Estimated Site Cost",
                est_cost,
                "State Allocation Pool",
                f"INR {float(row['approved_amount']):,.2f}",
            ],
            ["Nearest Grid Asset", grid_dist, "Estimated Spare Feeder", spare_kw],
            ["WorldPop 1km Density", pop_d, "NOAA VIIRS NTL", ntl],
            ["Nearest Toll Plaza", toll_km, "Highway Traffic Proxy", toll_pcu],
            [
                "Planned Total Power",
                f"{float(planned.get('total_power_kw', 0.0)):.1f} kW",
                "Grid Hookup Tier",
                str(planned.get("grid_tier", "N/A")),
            ],
        ]
        m_tbl = Table(metrics_data, colWidths=[3.8 * cm, 4.9 * cm, 3.8 * cm, 4.9 * cm])
        m_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f766e")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                ]
            )
        )
        story.extend([m_tbl, Spacer(1, 10)])

        story.append(Paragraph("3. Planned Charger Capacity Configuration", h2_style))
        unit_rows: list[list[str]] = [
            ["Charger Class", "Connector Type", "Unit Power (kW)", "Units", "Total kW"]
        ]
        if units:
            for u in units:
                cnt = int(u.get("count", 1))
                pkw = float(u.get("power_kw", 0.0))
                unit_rows.append(
                    [
                        str(u.get("charger_type", "")),
                        str(u.get("connector_type", "")),
                        f"{pkw:.1f}",
                        str(cnt),
                        f"{cnt * pkw:.1f}",
                    ]
                )
        else:
            unit_rows.append(["Not yet configured", "-", "0.0", "0", "0.0"])

        u_tbl = Table(unit_rows, colWidths=[4.2 * cm, 4.2 * cm, 3.0 * cm, 2.5 * cm, 3.5 * cm])
        u_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#334155")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                ]
            )
        )
        story.extend([u_tbl, Spacer(1, 10)])

        story.append(Paragraph("4. Site Justification & MCDA Scores", h2_style))
        story.append(Paragraph(f"<b>Policy Justification:</b> {pol_just_line}", body_style))
        story.append(Spacer(1, 4))
        if reasons:
            for rtxt in reasons:
                story.append(Paragraph(f"- {rtxt}", body_style))
        if factors:
            f_str = ", ".join(f"{k}: {float(v):.3f}" for k, v in factors.items())
            story.append(Spacer(1, 4))
            story.append(Paragraph(f"Normalized MCDA Factor Scores: {f_str}", small_style))
        story.append(Spacer(1, 10))

        story.append(Paragraph("Annex A. Verified Data Sources & Batch Freshness", h2_style))
        annex_rows: list[list[str]] = [["Source Name", "File Name", "Rows", "Completed At (UTC)"]]
        for src_r in sources[:12]:
            fin = src_r["finished_at"].strftime("%Y-%m-%d %H:%M") if src_r["finished_at"] else "N/A"
            annex_rows.append(
                [
                    str(src_r["source_name"]),
                    str(src_r["file_name"])[:38],
                    str(src_r["row_count"]),
                    fin,
                ]
            )
        a_tbl = Table(annex_rows, colWidths=[5.2 * cm, 6.2 * cm, 2.2 * cm, 3.8 * cm])
        a_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#475569")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                    ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cbd5e1")),
                ]
            )
        )
        story.append(a_tbl)
        story.append(Spacer(1, 6))
        story.append(
            Paragraph(
                "Attribution: Map & grid data (c) OpenStreetMap contributors (ODbL v1.0); "
                "Boundaries geoBoundaries (CC BY 4.0); Population WorldPop (CC BY 4.0); "
                "NTL NOAA VIIRS; VAHAN MoRTH; Traffic IHMCL/NHAI.",
                small_style,
            )
        )
        doc.build(story)

        dpr_id = str(uuid.uuid4())
        with eng.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO app.dprs (dpr_id, site_id, allocation_id, file_path, format, generated_at)
                    VALUES (CAST(:did AS uuid), CAST(:sid AS uuid), CAST(:aid AS uuid), :fp, 'pdf', now())
                    ON CONFLICT (site_id) DO UPDATE
                    SET allocation_id = EXCLUDED.allocation_id,
                        file_path = EXCLUDED.file_path,
                        format = EXCLUDED.format,
                        generated_at = now();
                    """
                ),
                {"did": dpr_id, "sid": sid, "aid": allocation_id, "fp": rel_path},
            )
        generated.append({"site_id": sid, "dpr_id": dpr_id, "file_path": rel_path})

    return generated
