"""Charging station deduplication using spatial blocking, haversine distance, and fuzzy matching (DATA_DICTIONARY D3)."""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from typing import Any

import pandas as pd
from rapidfuzz import fuzz

EARTH_RADIUS_KM = 6371.0
M_PER_KM = 1000.0


def _normalize_text(val: Any) -> str:
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return ""
    cleaned = re.sub(r"[^a-z0-9]+", " ", str(val).lower()).strip()
    return re.sub(r"\s+", " ", cleaned)


def _geohash_bucket(lat: float, lon: float, cell_deg: float = 0.001) -> tuple[int, int]:
    """~110 m spatial grid bucket (geohash-8 equivalent blocking)."""
    return int(math.floor(lat / cell_deg)), int(math.floor(lon / cell_deg))


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    rlat1, rlon1, rlat2, rlon2 = map(math.radians, (lat1, lon1, lat2, lon2))
    dlat = rlat2 - rlat1
    dlon = rlon2 - rlon1
    a = math.sin(dlat / 2.0) ** 2 + math.cos(rlat1) * math.cos(rlat2) * math.sin(dlon / 2.0) ** 2
    return 2.0 * EARTH_RADIUS_KM * M_PER_KM * math.asin(min(1.0, math.sqrt(a)))


class _UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def dedupe_stations(
    stations_df: pd.DataFrame,
    *,
    distance_m: float = 50.0,
    name_score_min: float = 75.0,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Deduplicate charging stations within `distance_m` using spatial blocking + operator/name match.

    Returns `(deduped_stations_df, conflicts_log_df)`.
    """
    if stations_df.empty:
        out = stations_df.copy()
        out["source_ids"] = "[]"
        return out, pd.DataFrame(
            columns=["canonical_id", "merged_station_ids", "reason", "max_dist_m"]
        )

    df = stations_df.reset_index(drop=True).copy()
    n = len(df)
    lats = df["lat"].to_numpy(dtype=float)
    lons = df["lon"].to_numpy(dtype=float)
    ops = [_normalize_text(v) for v in df["operator"].tolist()]
    names = [
        _normalize_text(v)
        for v in (
            df["station_name"].tolist()
            if "station_name" in df.columns
            else df["station_id"].tolist()
        )
    ]

    buckets: dict[tuple[int, int], list[int]] = defaultdict(list)
    for idx in range(n):
        buckets[_geohash_bucket(lats[idx], lons[idx])].append(idx)

    uf = _UnionFind(n)
    pair_reasons: dict[tuple[int, int], tuple[str, float]] = {}

    for idx in range(n):
        bi, bj = _geohash_bucket(lats[idx], lons[idx])
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for jdx in buckets.get((bi + di, bj + dj), ()):
                    if jdx <= idx:
                        continue
                    dist = _haversine_m(lats[idx], lons[idx], lats[jdx], lons[jdx])
                    if dist > distance_m:
                        continue
                    op_match = bool(ops[idx] and ops[idx] == ops[jdx])
                    name_sim = float(fuzz.token_sort_ratio(names[idx], names[jdx]))
                    if (
                        (op_match and name_sim >= name_score_min)
                        or (op_match and dist <= 15.0)
                        or (name_sim >= 90.0 and dist <= distance_m)
                    ):
                        uf.union(idx, jdx)
                        reason = (
                            "operator+fuzzy_name"
                            if op_match and name_sim >= name_score_min
                            else ("operator+colocated" if op_match else "high_name_sim")
                        )
                        pair_reasons[(idx, jdx)] = (reason, dist)

    clusters: dict[int, list[int]] = defaultdict(list)
    for idx in range(n):
        clusters[uf.find(idx)].append(idx)

    dedup_rows: list[dict[str, Any]] = []
    conflict_rows: list[dict[str, Any]] = []

    for members in clusters.values():
        primary_idx = members[0]
        row = df.iloc[primary_idx].to_dict()
        source_ids = [str(df.iloc[m]["station_id"]) for m in members]
        row["source_ids"] = json.dumps(source_ids)
        if "total_connectors" in df.columns:
            row["total_connectors"] = int(df.iloc[members]["total_connectors"].sum())
        if "total_power_kw" in df.columns:
            row["total_power_kw"] = float(df.iloc[members]["total_power_kw"].sum())
        if "unit_summary" in df.columns:
            summaries = list(
                dict.fromkeys(
                    str(v).strip()
                    for v in df.iloc[members]["unit_summary"].tolist()
                    if str(v).strip()
                )
            )
            row["charger_summary"] = " + ".join(summaries[:4]) + (
                f" (+{len(summaries) - 4} more)" if len(summaries) > 4 else ""
            )
        dedup_rows.append(row)

        if len(members) > 1:
            dists = [
                _haversine_m(lats[members[0]], lons[members[0]], lats[m], lons[m])
                for m in members[1:]
            ]
            reasons = sorted(
                {
                    pair_reasons[(min(a, b), max(a, b))][0]
                    for a in members
                    for b in members
                    if (min(a, b), max(a, b)) in pair_reasons
                }
            )
            conflict_rows.append(
                {
                    "canonical_id": str(row["station_id"]),
                    "merged_station_ids": json.dumps(source_ids),
                    "merged_count": len(members),
                    "reason": ",".join(reasons) if reasons else "cluster_transitive",
                    "max_dist_m": round(max(dists) if dists else 0.0, 2),
                }
            )

    deduped = pd.DataFrame(dedup_rows).reset_index(drop=True)
    conflicts = pd.DataFrame(conflict_rows)
    return deduped, conflicts


def evaluate_dedup(
    deduped_df: pd.DataFrame,
    raw_df: pd.DataFrame,
    ground_truth_col: str = "canonical_true_id",
) -> dict[str, float]:
    """Compute pairwise precision, recall, and F1 against planted ground truth cluster IDs."""
    if ground_truth_col not in raw_df.columns or raw_df.empty:
        return {"precision": 1.0, "recall": 1.0, "f1": 1.0}

    true_groups: dict[str, list[str]] = defaultdict(list)
    for _, row in raw_df.iterrows():
        true_groups[str(row[ground_truth_col])].append(str(row["station_id"]))

    true_pairs: set[tuple[str, str]] = set()
    for members in true_groups.values():
        s_members = sorted(members)
        for i in range(len(s_members)):
            for j in range(i + 1, len(s_members)):
                true_pairs.add((s_members[i], s_members[j]))

    pred_pairs: set[tuple[str, str]] = set()
    for raw_ids in deduped_df["source_ids"].tolist():
        members = sorted(json.loads(raw_ids))
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                pred_pairs.add((members[i], members[j]))

    tp = len(true_pairs & pred_pairs)
    precision = tp / len(pred_pairs) if pred_pairs else (1.0 if not true_pairs else 0.0)
    recall = tp / len(true_pairs) if true_pairs else 1.0
    f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    return {
        "precision": round(float(precision), 4),
        "recall": round(float(recall), 4),
        "f1": round(float(f1), 4),
        "true_pairs": float(len(true_pairs)),
        "pred_pairs": float(len(pred_pairs)),
        "tp": float(tp),
    }
