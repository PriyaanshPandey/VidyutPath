"""Experiment tracking, determinism, artifact persistence, and decision logging (NOTEBOOK_GUIDELINES §3)."""

from __future__ import annotations

import importlib.metadata
import json
import os
import random
import subprocess
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from evplan import __version__
from evplan.config.models import RunConfig


def seed_everything(seed: int) -> None:
    """Set deterministic RNG seeds across Python, NumPy, and environment."""
    random.seed(seed)
    np.random.seed(seed)
    os.environ["PYTHONHASHSEED"] = str(seed)


def _git_hash(repo_root: Path) -> str:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except OSError:
        pass
    return "no-git"


def _package_versions() -> dict[str, str]:
    tracked = ["numpy", "pandas", "scipy", "geopandas", "shapely", "highspy", "pydantic"]
    versions: dict[str, str] = {}
    for pkg in tracked:
        try:
            versions[pkg] = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            versions[pkg] = "not-installed"
    return versions


@dataclass
class RunContext:
    """Metadata and output paths for an active experiment/notebook run."""

    nb_id: str
    run_id: str
    seed: int
    output_dir: Path
    figs_dir: Path
    manifest_path: Path
    started_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


def start_run(
    cfg: RunConfig,
    nb_id: str,
    *,
    root_dir: Path | None = None,
    extra: dict[str, Any] | None = None,
) -> RunContext:
    """Seed RNGs, create output folders, and persist a run manifest JSON."""
    repo_root = root_dir or Path(__file__).resolve().parents[2]
    seed_everything(cfg.params.seed)

    results_base = Path(cfg.data_sources.experiments_results_dir)
    if not results_base.is_absolute():
        results_base = repo_root / results_base

    out_dir = results_base / nb_id
    figs_dir = out_dir / "figs"
    out_dir.mkdir(parents=True, exist_ok=True)
    figs_dir.mkdir(parents=True, exist_ok=True)

    manifest_path = out_dir / "manifest.json"
    ctx = RunContext(
        nb_id=nb_id,
        run_id=cfg.run_id,
        seed=cfg.params.seed,
        output_dir=out_dir,
        figs_dir=figs_dir,
        manifest_path=manifest_path,
    )
    manifest = {
        "nb_id": nb_id,
        "run_id": cfg.run_id,
        "evplan_version": __version__,
        "git_hash": _git_hash(repo_root),
        "seed": cfg.params.seed,
        "started_at": ctx.started_at,
        "packages": _package_versions(),
        "extra": extra or {},
    }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return ctx


def save_result(ctx: RunContext, name: str, data: pd.DataFrame | dict[str, Any]) -> Path:
    """Persist a result table (Parquet) or JSON payload inside the run directory."""
    if isinstance(data, pd.DataFrame):
        out_path = ctx.output_dir / f"{name}.parquet"
        data.to_parquet(out_path, index=False)
        return out_path
    out_path = ctx.output_dir / f"{name}.json"
    out_path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    return out_path


def save_fig(ctx: RunContext, name: str, fig: Any) -> Path:
    """Save a matplotlib or plotly figure into the run's figs/ directory."""
    if hasattr(fig, "savefig"):
        out_path = ctx.figs_dir / f"{name}.png"
        fig.savefig(out_path, dpi=150, bbox_inches="tight")
        return out_path
    if hasattr(fig, "write_html"):
        out_path = ctx.figs_dir / f"{name}.html"
        fig.write_html(str(out_path))
        return out_path
    raise TypeError(f"Unsupported figure object type: {type(fig).__name__}")


def record_decision(
    decision_id: str,
    decision: str,
    status: str,
    evidence: str,
    *,
    decision_log_path: Path | None = None,
) -> Path:
    """Append a structured decision row to Section B of DECISION_LOG.md."""
    log_path = decision_log_path or (Path(__file__).resolve().parents[2] / "DECISION_LOG.md")
    if not log_path.exists():
        log_path.write_text(
            "# DECISION_LOG.md\n\n## B. Additional design decisions\n"
            "| ID | Decision | Status | Evidence |\n|---|---|---|---|\n",
            encoding="utf-8",
        )
    content = log_path.read_text(encoding="utf-8")
    clean_dec = decision.replace("|", "/").replace("\n", " ").strip()
    clean_ev = evidence.replace("|", "/").replace("\n", " ").strip()
    row = f"| {decision_id} | {clean_dec} | {status} | {clean_ev} |"
    lines = content.splitlines()

    # Replace existing row if decision_id already exists in Section B
    updated = False
    for idx, line in enumerate(lines):
        if line.startswith(f"| {decision_id} |"):
            lines[idx] = row
            updated = True
            break
    if not updated:
        lines.append(row)

    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return log_path
