"""Experiment runner, manifest, result saving, and decision logging tests (P00)."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from evplan.config import load_config
from evplan.experiments import record_decision, save_fig, save_result, seed_everything, start_run


def test_start_run_save_and_record_decision(tmp_path: Path) -> None:
    cfg = load_config()
    seed_everything(cfg.params.seed)
    ctx = start_run(cfg, "NB00_test", root_dir=tmp_path)
    assert ctx.manifest_path.exists()
    manifest = json.loads(ctx.manifest_path.read_text(encoding="utf-8"))
    assert manifest["run_id"] == cfg.run_id
    assert manifest["seed"] == cfg.params.seed

    df = pd.DataFrame({"a": [1, 2], "b": [3.0, 4.0]})
    pq_path = save_result(ctx, "sample_table", df)
    assert pq_path.exists()

    json_path = save_result(ctx, "sample_meta", {"ok": True})
    assert json_path.exists()

    fig, ax = plt.subplots()
    ax.plot([0, 1], [0, 1])
    fig_path = save_fig(ctx, "sample_plot", fig)
    plt.close(fig)
    assert fig_path.exists()

    dec_log = tmp_path / "DECISION_LOG.md"
    record_decision(
        "D-TEST",
        "Use test threshold",
        "CONFIRMED",
        "sample_table.parquet",
        decision_log_path=dec_log,
    )
    assert (
        "| D-TEST | Use test threshold | CONFIRMED | sample_table.parquet |"
        in dec_log.read_text(encoding="utf-8")
    )
