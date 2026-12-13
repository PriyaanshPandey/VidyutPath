"""Bridge local workspace EV-Population/vahan data to forecast_engine without duplicating Datasets/."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

FE_DIR = Path(__file__).resolve().parent
REPO_ROOT = FE_DIR.parent


def verify_forecast_workspace() -> dict[str, object]:
    """Validate forecast_engine/artifacts and workspace EV-Population/vahan data parity."""
    vahan_dir = REPO_ROOT / "EV-Population" / "vahan"
    art_dir = FE_DIR / "artifacts"

    required_vahan = [
        "ev_rto_bov_master.csv",
        "ev_rto_bov_yearly.csv",
        "ev_state_totals.csv",
        "rto_district_mapping.csv",
    ]
    required_artifacts = [
        "forecasts_state.parquet",
        "history_state.parquet",
        "district_shares.parquet",
        "state_metrics.csv",
        "national_summary.json",
        "leaderboard.csv",
        "geo_coverage.csv",
        "best_params.json",
    ]

    vahan_status = {f: (vahan_dir / f).exists() for f in required_vahan}
    art_status = {f: (art_dir / f).exists() for f in required_artifacts}

    fc = pd.read_parquet(art_dir / "forecasts_state.parquet")
    hist = pd.read_parquet(art_dir / "history_state.parquet")
    summary = json.loads((art_dir / "national_summary.json").read_text(encoding="utf-8"))

    manifest = {
        "vahan_source_dir": str(vahan_dir.relative_to(REPO_ROOT)),
        "vahan_files_ok": all(vahan_status.values()),
        "vahan_files": vahan_status,
        "artifacts_ok": all(art_status.values()),
        "artifacts_files": art_status,
        "forecast_states_count": int(fc[fc["state"] != "All India"]["state"].nunique()),
        "history_months": f"{hist['month'].min()} -> {hist['month'].max()}",
        "forecast_months": f"{fc['month'].min()} -> {fc['month'].max()}",
        "national_summary": summary,
    }
    (FE_DIR / "workspace_data_manifest.json").write_text(
        json.dumps(manifest, indent=2, default=str), encoding="utf-8"
    )
    return manifest


if __name__ == "__main__":
    print(json.dumps(verify_forecast_workspace(), indent=2, default=str))
