"""YAML configuration loader with EVPLAN_* environment override support."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

from evplan.config.models import (
    ChargerTypesConfig,
    CostsConfig,
    DataSourcesConfig,
    ParamsConfig,
    PolicyConfig,
    RunConfig,
    ScenariosConfig,
    SolverConfig,
    WeightsConfig,
)
from evplan.exceptions import ConfigError


def _default_config_dir() -> Path:
    env_dir = os.getenv("EVPLAN_CONFIG_DIR")
    if env_dir:
        return Path(env_dir)
    return Path(__file__).resolve().parents[2] / "config"


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise ConfigError(f"Missing configuration file: {path}", details={"path": str(path)})
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except yaml.YAMLError as exc:
        raise ConfigError(
            f"Invalid YAML syntax in {path}: {exc}", details={"path": str(path)}
        ) from exc
    if not isinstance(data, dict):
        raise ConfigError(
            f"Config file must contain a mapping: {path}", details={"path": str(path)}
        )
    return data


def load_config(config_dir: Path | str | None = None) -> RunConfig:
    """Load, validate, and hash all configuration YAML files into a RunConfig."""
    cfg_path = Path(config_dir) if config_dir is not None else _default_config_dir()
    try:
        return RunConfig(
            params=ParamsConfig.model_validate(_read_yaml(cfg_path / "params.yaml")),
            charger_types=ChargerTypesConfig.model_validate(
                _read_yaml(cfg_path / "charger_types.yaml")
            ),
            costs=CostsConfig.model_validate(_read_yaml(cfg_path / "costs.yaml")),
            scenarios=ScenariosConfig.model_validate(_read_yaml(cfg_path / "scenarios.yaml")),
            solver=SolverConfig.model_validate(_read_yaml(cfg_path / "solver.yaml")),
            policy=PolicyConfig.model_validate(_read_yaml(cfg_path / "policy.yaml")),
            weights=WeightsConfig.model_validate(_read_yaml(cfg_path / "weights.yaml")),
            data_sources=DataSourcesConfig.model_validate(
                _read_yaml(cfg_path / "data_sources.yaml")
            ),
        )
    except ConfigError:
        raise
    except Exception as exc:
        raise ConfigError(f"Configuration validation failed: {exc}") from exc
