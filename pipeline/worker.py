"""Background job worker polling app.jobs with PostgreSQL FOR UPDATE SKIP LOCKED."""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.engine import Engine

from api.planner_engine import (
    recompute_state_benefit_curve,
    run_state_placement,
    run_state_placement_v2,
)
from db.connection import get_engine
from evplan.config.loader import load_config
from evplan.recsys.service_helpers import invalidate_supply_cache
from pipeline.dpr import generate_dprs_for_allocation

log = structlog.get_logger(__name__)


def _as_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    return dict(json.loads(str(raw)))


def _handle_shortlist_sites(payload: dict[str, Any], *, engine: Engine) -> dict[str, Any]:
    alloc_id = str(payload["allocation_id"])
    with engine.connect() as conn:
        alloc = (
            conn.execute(
                text(
                    "SELECT allocation_id, state_id, approved_amount "
                    "FROM app.allocations WHERE allocation_id = CAST(:aid AS uuid);"
                ),
                {"aid": alloc_id},
            )
            .mappings()
            .fetchone()
        )
    if alloc is None:
        raise ValueError(f"Allocation '{alloc_id}' not found")

    state_id = str(alloc["state_id"])
    approved_amount = float(alloc["approved_amount"])
    v2_res = run_state_placement_v2(
        state_id, approved_amount, horizon_year=2030, scenario="base", persist=True, engine=engine
    )

    site_rows_to_insert: list[dict[str, Any]] = []
    if v2_res.sites:
        cfg = load_config()
        with engine.connect() as conn:
            dmap_rows = conn.execute(
                text(
                    "SELECT candidate_id, district_id FROM core.candidate_sites_v2 WHERE state_id = :sid;"
                ),
                {"sid": state_id},
            ).fetchall()
        cand_dist_lookup = {str(r[0]): (str(r[1]) if r[1] else None) for r in dmap_rows}

        for s in v2_res.sites:
            units_list = []
            for cname, cnt in s.charger_mix.items():
                spec = cfg.charger_types.charger_types.get(cname)
                units_list.append(
                    {
                        "charger_type": cname,
                        "connector_type": spec.connector if spec else "CCS2",
                        "power_kw": float(spec.power_kw) if spec else 30.0,
                        "count": int(cnt),
                    }
                )
            site_rows_to_insert.append(
                {
                    "candidate_id": None,
                    "v2_candidate_id": s.site_id,
                    "district_id": cand_dist_lookup.get(s.site_id),
                    "site_name": s.poi_name,
                    "lon": float(s.lon),
                    "lat": float(s.lat),
                    "cost_inr": float(s.total_cost_inr),
                    "planned_cfg": {
                        "v2_candidate_id": s.site_id,
                        "charger_mix": s.charger_mix,
                        "units": units_list,
                        "total_units": sum(int(cnt) for cnt in s.charger_mix.values()),
                        "total_power_kw": float(s.kw_total),
                        "grid_tier": s.grid_tier,
                        "recommendation_run_id": v2_res.run_id,
                        "expected_demand_served_kwh_day": float(s.demand_served),
                    },
                    "scores": {
                        "score": float(s.score),
                        "factor_scores": s.score_components,
                        "recommendation_reasons": s.reason_codes,
                        "policy_gap_closed": float(s.policy_gap_closed),
                        "confidence": s.confidence,
                        "needs_manual_check": bool(s.needs_manual_check),
                    },
                }
            )
    else:
        res_v1 = run_state_placement(state_id, approved_amount, engine=engine)
        for s1 in res_v1.sites:
            site_rows_to_insert.append(
                {
                    "candidate_id": s1.candidate_id,
                    "v2_candidate_id": None,
                    "district_id": s1.district_id,
                    "site_name": s1.site_name,
                    "lon": float(s1.longitude),
                    "lat": float(s1.latitude),
                    "cost_inr": float(s1.estimated_cost_inr),
                    "planned_cfg": s1.planned_config,
                    "scores": s1.reasoning_scores,
                }
            )

    inserted_site_ids: list[str] = []
    with engine.begin() as conn:
        for item in site_rows_to_insert:
            v2_cid = item.get("v2_candidate_id")
            if v2_cid:
                existing_sid = conn.execute(
                    text(
                        "SELECT site_id FROM app.sites "
                        "WHERE allocation_id = CAST(:aid AS uuid) "
                        "AND planned_config->>'v2_candidate_id' = :vcid;"
                    ),
                    {"aid": alloc_id, "vcid": str(v2_cid)},
                ).scalar_one_or_none()
            else:
                existing_sid = conn.execute(
                    text(
                        "SELECT site_id FROM app.sites "
                        "WHERE allocation_id = CAST(:aid AS uuid) AND candidate_id = :cid;"
                    ),
                    {"aid": alloc_id, "cid": item["candidate_id"]},
                ).scalar_one_or_none()
            if existing_sid is not None:
                inserted_site_ids.append(str(existing_sid))
                continue

            site_id = str(uuid.uuid4())
            conn.execute(
                text(
                    """
                    INSERT INTO app.sites (
                        site_id, allocation_id, state_id, candidate_id, district_id, site_name,
                        geom, status, estimated_cost_inr, planned_config, reasoning_scores
                    )
                    VALUES (
                        CAST(:site_id AS uuid), CAST(:aid AS uuid), :sid, :cid, :did, :sname,
                        ST_SetSRID(ST_MakePoint(:lon, :lat), 4326), 'shortlisted',
                        :cost_inr, CAST(:planned_cfg AS jsonb), CAST(:scores AS jsonb)
                    );
                    """
                ),
                {
                    "site_id": site_id,
                    "aid": alloc_id,
                    "sid": state_id,
                    "cid": item["candidate_id"],
                    "did": item["district_id"],
                    "sname": item["site_name"],
                    "lon": item["lon"],
                    "lat": item["lat"],
                    "cost_inr": item["cost_inr"],
                    "planned_cfg": json.dumps(item["planned_cfg"]),
                    "scores": json.dumps(item["scores"]),
                },
            )
            inserted_site_ids.append(site_id)

        dpr_job_id = str(uuid.uuid4())
        conn.execute(
            text(
                """
                INSERT INTO app.jobs (job_id, job_type, payload, status)
                VALUES (
                    CAST(:jid AS uuid), 'generate_dpr', CAST(:payload AS jsonb), 'queued'
                );
                """
            ),
            {
                "jid": dpr_job_id,
                "payload": json.dumps({"allocation_id": alloc_id, "state_id": state_id}),
            },
        )

    return {
        "allocation_id": alloc_id,
        "state_id": state_id,
        "recommendation_run_id": v2_res.run_id if v2_res.sites else None,
        "sites_shortlisted": len(inserted_site_ids),
        "dpr_job_id": dpr_job_id,
    }


def _handle_generate_dpr(payload: dict[str, Any], *, engine: Engine) -> dict[str, Any]:
    alloc_id = str(payload["allocation_id"])
    docs = generate_dprs_for_allocation(alloc_id, engine=engine)
    return {"allocation_id": alloc_id, "dprs_generated": len(docs), "files": docs}


def _handle_recompute_state(payload: dict[str, Any], *, engine: Engine) -> dict[str, Any]:
    state_id = str(payload["state_id"])
    invalidate_supply_cache(state_id)
    return recompute_state_benefit_curve(state_id, engine=engine)


def process_next_job(*, engine: Engine | None = None) -> dict[str, Any] | None:
    """Claim one queued job via `FOR UPDATE SKIP LOCKED`, execute it, and record completion/failure."""
    eng = engine or get_engine()
    claimed: dict[str, Any] | None = None

    with eng.begin() as conn:
        row = (
            conn.execute(
                text(
                    """
                    SELECT job_id, job_type, payload
                    FROM app.jobs
                    WHERE status = 'queued'
                    ORDER BY created_at ASC, job_id ASC
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1;
                    """
                )
            )
            .mappings()
            .fetchone()
        )
        if row is None:
            return None

        job_id = str(row["job_id"])
        job_type = str(row["job_type"])
        payload = _as_dict(row["payload"])
        conn.execute(
            text(
                "UPDATE app.jobs SET status = 'running', started_at = now(), error = NULL "
                "WHERE job_id = CAST(:jid AS uuid);"
            ),
            {"jid": job_id},
        )
        claimed = {"job_id": job_id, "job_type": job_type, "payload": payload}

    assert claimed is not None
    job_id = str(claimed["job_id"])
    job_type = str(claimed["job_type"])
    payload = dict(claimed["payload"])

    try:
        if job_type == "shortlist_sites":
            outcome = _handle_shortlist_sites(payload, engine=eng)
        elif job_type == "generate_dpr":
            outcome = _handle_generate_dpr(payload, engine=eng)
        elif job_type == "recompute_state":
            outcome = _handle_recompute_state(payload, engine=eng)
        else:
            raise ValueError(f"Unknown job_type '{job_type}'")

        with eng.begin() as conn:
            conn.execute(
                text(
                    "UPDATE app.jobs SET status = 'done', finished_at = now() "
                    "WHERE job_id = CAST(:jid AS uuid);"
                ),
                {"jid": job_id},
            )
        log.info("worker.job_done", job_id=job_id, job_type=job_type, outcome=outcome)
        return {"job_id": job_id, "job_type": job_type, "status": "done", "outcome": outcome}
    except Exception as exc:
        with eng.begin() as conn:
            conn.execute(
                text(
                    "UPDATE app.jobs SET status = 'failed', finished_at = now(), error = :err "
                    "WHERE job_id = CAST(:jid AS uuid);"
                ),
                {"jid": job_id, "err": str(exc)},
            )
        log.error("worker.job_failed", job_id=job_id, job_type=job_type, error=str(exc))
        raise


def run_worker_until_empty(
    *,
    max_jobs: int = 50,
    engine: Engine | None = None,
) -> list[dict[str, Any]]:
    """Drain queued jobs sequentially cleanly (useful for tests & `--once`)."""
    eng = engine or get_engine()
    results: list[dict[str, Any]] = []
    for _ in range(max_jobs):
        res = process_next_job(engine=eng)
        if res is None:
            break
        results.append(res)
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="URJA-X app.jobs PostgreSQL worker")
    parser.add_argument(
        "--once", action="store_true", help="Process all currently queued jobs and exit."
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=2.0,
        help="Polling sleep in seconds when queue is empty (default: 2.0).",
    )
    args = parser.parse_args(argv)
    eng = get_engine()

    if args.once:
        done = run_worker_until_empty(engine=eng)
        print(json.dumps({"processed": len(done), "jobs": done}, indent=2, default=str))
        return 0

    log.info("worker.started", poll_interval_s=args.poll_interval)
    while True:
        did = process_next_job(engine=eng)
        if did is None:
            time.sleep(args.poll_interval)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
