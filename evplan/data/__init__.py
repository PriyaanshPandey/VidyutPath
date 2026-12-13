"""Data ingestion, Pandera validation, station deduplication, and map layers (DATA_DICTIONARY D1-D15)."""

from evplan.data.dedup import dedupe_stations, evaluate_dedup
from evplan.data.ingest import DatasetBundle, load_all, load_real_india, match_admin_names
from evplan.data.layers import build_national_map_layers
from evplan.data.schemas import SCHEMA_REGISTRY, validate_table

__all__ = [
    "DatasetBundle",
    "SCHEMA_REGISTRY",
    "validate_table",
    "dedupe_stations",
    "evaluate_dedup",
    "load_all",
    "load_real_india",
    "match_admin_names",
    "build_national_map_layers",
]
