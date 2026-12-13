"""CLI entry point for `python -m evplan.synth` / `make synth`."""

from __future__ import annotations

from pathlib import Path

from evplan.config import load_config
from evplan.synth.india import make_india


def main() -> None:
    cfg = load_config()
    out_dir = Path(cfg.data_sources.fixtures_dir) / "synthetic_india"
    bundle = make_india(seed=cfg.params.seed, cfg=cfg, output_dir=out_dir)
    print(
        f"Generated synthetic_india fixture at {out_dir} "
        f"(states={len(bundle.admin_boundaries[bundle.admin_boundaries['level'] == 'state'])}, "
        f"cities={len(bundle.admin_boundaries[bundle.admin_boundaries['level'] == 'city'])}, "
        f"stations={len(bundle.charging_stations)})"
    )


if __name__ == "__main__":
    main()
