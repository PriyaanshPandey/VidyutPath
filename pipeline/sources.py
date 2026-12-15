"""Source registry loader & data_lake/inbox automatic file discovery."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCES_YAML = REPO_ROOT / "pipeline" / "sources.yaml"


def load_source_registry(path: Path = DEFAULT_SOURCES_YAML) -> dict[str, Any]:
    """Load pipeline/sources.yaml registry."""
    if not path.exists():
        raise FileNotFoundError(f"Source registry not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "sources" not in data:
        raise ValueError(f"Invalid source registry format in {path}")
    return data


def resolve_chargers_input(
    registry: dict[str, Any] | None = None,
    *,
    since: datetime | None = None,
) -> tuple[Path | None, str]:
    """Pick newest CSV from data_lake/inbox/chargers/ if present, else fallback_local_file.

    Returns ``(path_or_none_if_filtered_by_since, origin_label)``.
    """
    reg = registry or load_source_registry()
    src = reg["sources"]["chargers_public"]
    inbox_dir = REPO_ROOT / str(src["location"])
    inbox_csvs = (
        sorted(
            (p for p in inbox_dir.glob("*.csv") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if inbox_dir.exists()
        else []
    )

    if inbox_csvs:
        chosen = inbox_csvs[0]
        origin = "manual_upload:inbox"
    else:
        chosen = REPO_ROOT / str(src["fallback_local_file"])
        origin = "local_file:fallback"

    if not chosen.exists():
        return None, f"{origin}:missing"

    if since is not None:
        mtime = datetime.fromtimestamp(chosen.stat().st_mtime, tz=since.tzinfo)
        if mtime < since:
            return None, f"{origin}:skipped_before_since"

    return chosen, origin


def resolve_vahan_input_dir(
    registry: dict[str, Any] | None = None,
    *,
    since: datetime | None = None,
) -> tuple[Path | None, str]:
    """Pick data_lake/inbox/vahan/ if it contains all 4 required CSVs, else fallback_local_dir."""
    reg = registry or load_source_registry()
    src = reg["sources"]["vahan_ev_registrations"]
    inbox_dir = REPO_ROOT / str(src["location"])
    req_files = list(src["expected_schema"]["required_files"])

    has_inbox_bundle = inbox_dir.exists() and all(
        (inbox_dir / fname).is_file() for fname in req_files
    )
    if has_inbox_bundle:
        chosen_dir = inbox_dir
        origin = "manual_upload:inbox"
    else:
        chosen_dir = REPO_ROOT / str(src["fallback_local_dir"])
        origin = "local_file:fallback"

    if not chosen_dir.exists():
        return None, f"{origin}:missing"

    if since is not None:
        latest_mtime = max(
            datetime.fromtimestamp((chosen_dir / fname).stat().st_mtime, tz=since.tzinfo)
            for fname in req_files
            if (chosen_dir / fname).is_file()
        )
        if latest_mtime < since:
            return None, f"{origin}:skipped_before_since"

    return chosen_dir, origin


def resolve_traffic_input_dir(
    registry: dict[str, Any] | None = None,
    *,
    since: datetime | None = None,
) -> tuple[Path | None, str]:
    """Pick data_lake/inbox/traffic/ if CSVs exist there, else fallback_local_dir."""
    reg = registry or load_source_registry()
    src = reg["sources"]["ihmcl_toll_traffic"]
    inbox_dir = REPO_ROOT / str(src["location"])
    inbox_csvs = list(inbox_dir.glob("*.csv")) if inbox_dir.exists() else []

    if inbox_csvs:
        chosen_dir = inbox_dir
        origin = "manual_upload:inbox"
    else:
        chosen_dir = REPO_ROOT / str(src["fallback_local_dir"])
        origin = "local_file:fallback"

    csvs = list(chosen_dir.glob("*.csv")) if chosen_dir.exists() else []
    if not csvs:
        return None, f"{origin}:missing"

    if since is not None:
        latest_mtime = max(datetime.fromtimestamp(p.stat().st_mtime, tz=since.tzinfo) for p in csvs)
        if latest_mtime < since:
            return None, f"{origin}:skipped_before_since"

    return chosen_dir, origin
