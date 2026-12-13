"""Configuration loading and hashing determinism tests (P00)."""

from __future__ import annotations

from pathlib import Path

import pytest

from evplan.config import RunConfig, load_config
from evplan.exceptions import ConfigError


def test_load_config_determinism() -> None:
    cfg1 = load_config()
    cfg2 = load_config()
    assert isinstance(cfg1, RunConfig)
    assert cfg1.run_id == cfg2.run_id
    assert len(cfg1.run_id) == 16


def test_load_config_env_override_changes_run_id(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cfg_dir = tmp_path / "config"
    src_dir = Path(__file__).resolve().parents[2] / "config"
    cfg_dir.mkdir()
    for yml in src_dir.glob("*.yaml"):
        (cfg_dir / yml.name).write_text(yml.read_text(encoding="utf-8"), encoding="utf-8")

    base_id = load_config(cfg_dir).run_id
    policy_path = cfg_dir / "policy.yaml"
    policy_path.write_text(
        policy_path.read_text(encoding="utf-8").replace("alpha: 1.0", "alpha: 2.0"),
        encoding="utf-8",
    )
    changed_id = load_config(cfg_dir).run_id
    assert base_id != changed_id


def test_missing_config_raises_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_config(tmp_path)
