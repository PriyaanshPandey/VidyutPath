"""U-02: Charging station deduplication tests on labelled and synthetic fixtures (TESTING.md)."""

from __future__ import annotations

import pandas as pd

from evplan.data.dedup import dedupe_stations, evaluate_dedup
from evplan.synth import make_india


def test_u02_merges_same_site_duplicates_keeps_distinct() -> None:
    df = pd.DataFrame(
        {
            "station_id": ["A1", "A2", "B1"],
            "station_name": [
                "Tata Power Hub Sector 14",
                "Tata Power Hub Sec-14",
                "Ather Grid Mall",
            ],
            "canonical_true_id": ["TRUE_A", "TRUE_A", "TRUE_B"],
            "lat": [28.45950, 28.45965, 28.47000],  # ~17 m apart vs >1 km
            "lon": [77.02660, 77.02665, 77.04000],
            "operator": ["Tata Power", "Tata Power", "Ather"],
            "total_connectors": [2, 1, 2],
            "total_power_kw": [60.0, 30.0, 6.6],
        }
    )
    deduped, conflicts = dedupe_stations(df, distance_m=50.0, name_score_min=75.0)
    assert len(deduped) == 2
    assert len(conflicts) == 1
    metrics = evaluate_dedup(deduped, df)
    assert metrics["precision"] == 1.0
    assert metrics["recall"] == 1.0
    assert metrics["f1"] == 1.0


def test_u02_synth_india_planted_dedup_f1() -> None:
    bundle = make_india(seed=20261212)
    raw = bundle.extra["raw_stations_with_truth"]
    metrics = evaluate_dedup(bundle.charging_stations, raw)
    assert metrics["f1"] >= 0.95, f"Unexpected dedup F1 drop: {metrics}"
