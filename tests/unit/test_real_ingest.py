"""All-India real-data ingestion, validation, and map-layer tests (P01)."""

from __future__ import annotations

import json
from pathlib import Path

from evplan.config import load_config
from evplan.data import build_national_map_layers, load_all


def test_real_india_ingest_and_layers(tmp_path: Path) -> None:
    cfg = load_config()
    bundle = load_all(cfg, tier="REAL", save_snapshot=True, use_cache=False)

    states = bundle.admin_boundaries[bundle.admin_boundaries["level"] == "state"]
    assert len(states) == 36
    assert bundle.quality_report["vahan_summary"]["d4_state_matched"] == 36
    assert bundle.quality_report["vahan_summary"]["state_reconciliation_max_diff"] == 0.0
    assert bundle.quality_report["vahan_summary"]["total_bov"] > 6_000_000
    assert 20_000 < len(bundle.charging_stations) < 35_000
    assert len(bundle.charger_units) == bundle.quality_report["charger_summary"]["valid_rows"]
    assert len(bundle.traffic_aadt) == 866
    assert set(bundle.ev_registrations["provenance"].unique()) == {"OBS"}

    snap_manifest = Path(cfg.data_sources.snapshots_dir) / bundle.snapshot_id / "manifest.json"
    qual_report = Path(cfg.data_sources.quality_reports_dir) / bundle.snapshot_id / "report.json"
    assert snap_manifest.exists()
    assert qual_report.exists()
    parsed = json.loads(qual_report.read_text(encoding="utf-8"))
    assert parsed["tables"]["charging_stations"]["status"] == "PASS"

    layers = build_national_map_layers(bundle, tmp_path / "layers")
    assert layers["chargers_geojson"].exists()
    assert layers["states_ev_density_geojson"].exists()
