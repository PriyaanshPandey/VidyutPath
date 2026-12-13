"""FastAPI application exposing All-India 36-state analytics, planning & explainability API."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse

from evplan import __version__
from evplan.alloc_state import NationalPlanResult
from evplan.api.schemas import (
    HealthResponse,
    PlanRequest,
    PlanSummaryResponse,
    ScenarioCompareRequest,
)
from evplan.api.service import PlannerService
from evplan.exceptions import EvplanError
from evplan.forecast import ForecastPathway


def create_app(*, root_dir: Path | None = None, tier: str = "REAL") -> FastAPI:
    """Instantiate configured FastAPI app with CORS & typed exception mapping."""
    service = PlannerService(root_dir=root_dir, tier=tier)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> Any:
        service.warm_up()
        yield

    app = FastAPI(
        title="Urja-X / EVPLAN All-India API",
        version=__version__,
        description="Budget-driven hierarchical EV charging infrastructure planner across all 36 Indian States/UTs.",
        lifespan=lifespan,
    )
    app.add_middleware(GZipMiddleware, minimum_size=1000)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.service = service

    @app.exception_handler(EvplanError)
    async def _evplan_err_handler(_: Request, exc: EvplanError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.http_status,
            content={"code": exc.code, "message": exc.message, "details": exc.details},
        )

    @app.get("/v1/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        gaps = service.state_gaps()
        b = service.bundle
        return HealthResponse(
            status="ok",
            version=__version__,
            snapshot_id=b.snapshot_id,
            snapshot_date=b.snapshot_date,
            n_states=len(gaps),
            n_existing_stations=len(b.charging_stations),
            n_valid_charger_units=len(b.charger_units),
        )

    @app.get("/v1/data/quality")
    def data_quality() -> dict[str, Any]:
        b = service.bundle
        return {
            "tier": b.tier,
            "snapshot_id": b.snapshot_id,
            "snapshot_date": b.snapshot_date,
            "quality_report": b.quality_report,
            "quarantine_counts": {k: len(df) for k, df in b.quarantine.items()},
            "dedup_conflicts": len(b.dedup_conflicts),
        }

    @app.get("/v1/map/chargers")
    def map_chargers(
        state_code: str | None = Query(default=None),
        limit: int = Query(default=27 * 1000, ge=1, le=30 * 1000),
    ) -> dict[str, Any]:
        rows = service.chargers(state_code=state_code, limit=limit)
        return {"count": len(rows), "stations": rows}

    @app.get("/v1/map/districts")
    def map_districts(
        state_code: str = Query(...),
        plan_id: str | None = Query(default=None),
    ) -> dict[str, Any]:
        return service.districts_geojson(state_code=state_code, plan_id=plan_id)

    @app.get("/v1/map/accessibility")
    def map_accessibility() -> dict[str, Any]:
        return service.state_accessibility_geojson()

    @app.get("/v1/map/highways")
    def map_highways() -> dict[str, Any]:
        return service.highways_geojson()

    @app.get("/v1/map/traffic")
    def map_traffic() -> dict[str, Any]:
        rows = service.traffic_plazas()
        return {"count": len(rows), "plazas": rows}

    @app.get("/v1/gaps/states")
    def gaps_states() -> dict[str, Any]:
        df = service.state_gaps()
        return {"n_states": len(df), "states": df.to_dict(orient="records")}

    @app.get("/v1/gaps/states/{state_code}/cities")
    def gaps_state_cities(state_code: str) -> dict[str, Any]:
        rows = service.city_gaps_for_state(state_code)
        return {"state_code": state_code, "count": len(rows), "cities": rows}

    @app.post("/v1/plans", response_model=PlanSummaryResponse)
    def create_plan(req: PlanRequest) -> PlanSummaryResponse:
        pid, res = service.create_or_get_plan(
            budget_inr_cr=req.budget_inr_cr,
            scenario=req.scenario,
            alpha=req.alpha,
            state_max_share=req.state_max_share,
            tier=req.tier,
            max_cities_per_state=req.max_cities_per_state,
            target_year=req.target_year,
            forecast_pathway=req.forecast_pathway,
        )
        return _plan_to_summary(pid, res)

    @app.get("/v1/plans/{plan_id}", response_model=PlanSummaryResponse)
    def get_plan(plan_id: str) -> PlanSummaryResponse:
        try:
            res = service.get_plan(plan_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return _plan_to_summary(plan_id, res)

    @app.get("/v1/plans/{plan_id}/states")
    def get_plan_states(plan_id: str) -> dict[str, Any]:
        try:
            res = service.get_plan(plan_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {
            "plan_id": plan_id,
            "n_states": len(res.state_summary),
            "states": res.state_summary.to_dict(orient="records"),
        }

    @app.get("/v1/plans/{plan_id}/states/{state_code}/cities")
    def get_plan_state_cities(plan_id: str, state_code: str) -> dict[str, Any]:
        try:
            res = service.get_plan(plan_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        sub = res.city_summary[res.city_summary["state_code"] == state_code].sort_values(
            ["spend_inr", "O1_delta_sigma"], ascending=False
        )
        return {
            "plan_id": plan_id,
            "state_code": state_code,
            "cities": sub.to_dict(orient="records"),
        }

    @app.get("/v1/plans/{plan_id}/cities/{city_id}/sites")
    def get_plan_city_sites(plan_id: str, city_id: str) -> dict[str, Any]:
        try:
            rows = service.sites_for_city(plan_id, city_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"plan_id": plan_id, "city_id": city_id, "sites": rows}

    @app.get("/v1/plans/{plan_id}/sites/{site_id}/explain")
    def explain_plan_site(plan_id: str, site_id: str) -> dict[str, Any]:
        try:
            return service.explain_site_by_id(plan_id, site_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/v1/plans/{plan_id}/ledger")
    def get_plan_ledger(
        plan_id: str,
        limit: int = Query(default=500, ge=1, le=5000),
    ) -> dict[str, Any]:
        try:
            res = service.get_plan(plan_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        df = res.ledger.to_dataframe()
        return {
            "plan_id": plan_id,
            "total_inr": res.ledger.total_float(),
            "by_component": {k: float(v) for k, v in res.ledger.by_component().items()},
            "invariants": res.invariants,
            "entries": df.head(limit).to_dict(orient="records"),
        }

    @app.post("/v1/scenarios/compare")
    def compare_scenarios(req: ScenarioCompareRequest) -> dict[str, Any]:
        rows = service.compare_scenarios(
            budget_inr_cr=req.budget_inr_cr,
            scenarios=req.scenarios,
            alphas=req.alphas,
            tier=req.tier,
        )
        return {"comparisons": rows}

    @app.get("/v1/methods/weights")
    def method_weights(setting: str = Query(default="urban")) -> dict[str, Any]:
        return service.weights_overview(setting=setting)

    @app.get("/v1/experiments/{nb_id}")
    def get_experiment(nb_id: str) -> dict[str, Any]:
        try:
            return service.experiment_details(nb_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/v1/experiments/{nb_id}/figs/{fig_name}")
    def get_experiment_figure(nb_id: str, fig_name: str) -> FileResponse:
        fig_path = (
            service.root_dir
            / service.cfg.data_sources.experiments_results_dir
            / nb_id
            / "figs"
            / fig_name
        )
        if not fig_path.exists():
            raise HTTPException(status_code=404, detail=f"Figure '{fig_name}' not found")
        return FileResponse(fig_path, media_type="image/png")

    @app.get("/v1/forecast/overview")
    def forecast_overview() -> dict[str, Any]:
        return service.forecast_overview()

    @app.get("/v1/forecast/state")
    def forecast_state(
        state: str = Query(default="All India"),
        target_year: int = Query(default=2030, ge=2026, le=2035),
        pathway: Annotated[ForecastPathway, Query()] = "base",
    ) -> dict[str, Any]:
        return service.forecast_state(state=state, target_year=target_year, pathway=pathway)

    @app.get("/v1/forecast/charger-need")
    def forecast_charger_need(
        target_year: int = Query(default=2030, ge=2026, le=2035),
        pathway: Annotated[ForecastPathway, Query()] = "base",
    ) -> dict[str, Any]:
        return service.forecast_charger_needs(target_year=target_year, pathway=pathway)

    return app


def _plan_to_summary(plan_id: str, res: NationalPlanResult) -> PlanSummaryResponse:
    st_df = res.state_summary
    return PlanSummaryResponse(
        plan_id=plan_id,
        run_id=res.run_id,
        scenario=res.scenario,
        tier=res.tier,
        alpha=res.alpha,
        target_year=int(res.extra.get("target_year", 2026)),
        forecast_pathway=str(res.extra.get("forecast_pathway", "base")),
        requested_budget_inr=res.requested_budget_inr,
        total_spend_inr=res.total_spend_inr,
        residual_unspent_inr=res.residual_unspent_inr,
        reconciliation_rounds=res.reconciliation_rounds,
        n_states=len(st_df),
        n_funded_states=int((st_df["actual_spend_inr"] > 0).sum()) if not st_df.empty else 0,
        n_cities=len(res.city_results),
        n_open_sites=int(st_df["open_sites"].sum()) if not st_df.empty else 0,
        n_new_chargers=int(st_df["new_units"].sum()) if not st_df.empty else 0,
        total_added_kwh_day=float(st_df["added_served_kwh_day"].sum()) if not st_df.empty else 0.0,
        invariants=res.invariants,
    )


app = create_app()
