"""Phase 4: Site Scoring v2 (robust regional scaling, AHP + Entropy weights, hard filters, reasons, LightGBM prior)."""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import h3
import lightgbm as lgb
import numpy as np
import pandas as pd
from pyproj import Transformer
from scipy.spatial import cKDTree
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.model_selection import GroupKFold
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine
from evplan.recsys.schemas import (
    PolicyRecsysConfig,
    ScoringWeightsV2Config,
    load_recsys_policy,
    load_scoring_weights_v2,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
WGS84_TO_LCC = Transformer.from_crs("EPSG:4326", "EPSG:7755", always_xy=True)

SAATY_RI = {1: 0.0, 2: 0.0, 3: 0.58, 4: 0.90, 5: 1.12, 6: 1.24, 7: 1.32, 8: 1.41, 9: 1.45}

REASON_LABELS = {
    "demand_served_potential": "High nearby EV charging demand",
    "gap_relief": "High unmet E2SFCA accessibility gap",
    "policy_gap_closed": "Closes MoP/PM E-DRIVE policy spacing gap",
    "traffic_exposure": "Strong highway toll corridor traffic",
    "dwell_suitability": "High-dwell commercial / fuel parcel",
    "grid_readiness": "Strong substation / feeder proximity",
    "site_accessibility": "Direct high-class road access",
    "operator_prior": "Strong revealed operator site-type match",
}


@dataclass(frozen=True)
class SiteScoringSummary:
    horizon_years: list[int]
    total_scored_rows: int
    candidates_per_horizon: int
    eligible_count: int
    excluded_count: int
    exclusion_breakdown: dict[str, int]
    region_counts: dict[str, int]
    ahp_cr_by_region: dict[str, float]
    blended_weights_by_region: dict[str, dict[str, float]]
    prior_cv_auc: float | None
    prior_cv_brier: float | None
    runtime_seconds: float
    ahp_doc_path: str


def compute_ahp_weights(matrix: list[list[float]]) -> tuple[np.ndarray, float]:
    """Compute principal right-eigenvector AHP weights and Saaty Consistency Ratio (CR)."""
    mat = np.asarray(matrix, dtype=np.float64)
    n = mat.shape[0]
    if mat.shape != (n, n) or n < 2:
        raise ValueError(f"AHP matrix must be square >= 2x2, got {mat.shape}")
    eigvals, eigvecs = np.linalg.eig(mat)
    idx = int(np.argmax(eigvals.real))
    lam_max = float(eigvals[idx].real)
    vec = np.abs(eigvecs[:, idx].real)
    w = vec / float(vec.sum())
    if n <= 2:
        return w, 0.0
    ci = max(0.0, (lam_max - n) / float(n - 1))
    ri = SAATY_RI.get(n, 1.49)
    cr = ci / ri if ri > 0 else 0.0
    return w, float(cr)


def compute_entropy_weights(values: np.ndarray) -> np.ndarray:
    """Compute Shannon entropy objective weights across a non-negative `(n_samples, n_criteria)` matrix."""
    x = np.maximum(0.0, np.asarray(values, dtype=np.float64))
    n, m = x.shape
    if n <= 1:
        return np.full(m, 1.0 / m, dtype=np.float64)
    col_sums = x.sum(axis=0)
    k = 1.0 / float(np.log(n))
    div = np.zeros(m, dtype=np.float64)
    for j in range(m):
        if col_sums[j] <= 1e-12:
            div[j] = 0.0
            continue
        p = x[:, j] / col_sums[j]
        nz = p > 1e-12
        ej = -k * float(np.sum(p[nz] * np.log(p[nz])))
        div[j] = max(0.0, 1.0 - ej)
    if div.sum() <= 1e-12:
        return np.full(m, 1.0 / m, dtype=np.float64)
    return div / float(div.sum())


def robust_percentile_scale(
    raw: np.ndarray, *, low_q: float = 0.02, high_q: float = 0.98
) -> tuple[np.ndarray, float, float]:
    """Scale values to `[0, 1]` using quantile clipping `(p_low, p_high)`."""
    arr = np.asarray(raw, dtype=np.float64)
    if len(arr) == 0:
        return arr, 0.0, 1.0
    lo = float(np.quantile(arr, low_q))
    hi = float(np.quantile(arr, high_q))
    if hi - lo <= 1e-12:
        scaled = np.where(arr > 0.0, 1.0, 0.0) if hi > 0.0 else np.zeros_like(arr)
        return np.asarray(scaled, dtype=np.float64), lo, hi
    clipped = np.clip(arr, lo, hi)
    return np.asarray((clipped - lo) / (hi - lo), dtype=np.float64), lo, hi


def classify_region_types(df: pd.DataFrame, policy: PolicyRecsysConfig) -> np.ndarray:
    """Classify candidates into `metro | highway | urban | rural` cleanly from config cutoffs."""
    rc = policy.scoring_v2.region_classification
    pop = df["pop_density"].astype(float).to_numpy()
    road_cls = df["road_class"].fillna("").astype(str).to_numpy()
    has_corr = df["corridor_ref"].notna().to_numpy()
    is_virt = df["poi_type"].astype(str).eq("corridor_virtual").to_numpy()
    hw_classes = set(rc.highway_road_classes)
    is_hw_class = np.isin(road_cls, list(hw_classes))

    out = np.full(len(df), "rural", dtype=object)
    out[pop >= float(rc.urban_min_pop_km2)] = "urban"
    out[has_corr & (is_hw_class | is_virt)] = "highway"
    # High-density non-virtual metro cores stay metro
    out[(pop >= float(rc.metro_min_pop_km2)) & (~is_virt)] = "metro"
    return out


def compute_grid_upgrade_cost_and_tier(
    df: pd.DataFrame,
    region_types: np.ndarray,
    policy: PolicyRecsysConfig,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute BEE upstream + SERC 11 kV line-extension upgrade cost (INR) and discrete grid tier."""
    bench = policy.cost_benchmarks
    ref_kw = float(policy.scoring_v2.default_station_kw_for_grid_cost)
    if ref_kw <= 50.0:
        up_cost = float(bench.upstream_station_upgrade_inr.up_to_50_kw)
    elif ref_kw <= 100.0:
        up_cost = float(bench.upstream_station_upgrade_inr.up_to_100_kw)
    elif ref_kw <= 150.0:
        up_cost = float(bench.upstream_station_upgrade_inr.up_to_150_kw)
    else:
        up_cost = float(bench.upstream_station_upgrade_inr.above_150_kw)

    per_km_over = float(bench.line_extension_11kv_inr_per_km.default_overhead_inr_per_km)
    per_km_ug = float(bench.line_extension_11kv_inr_per_km.default_underground_inr_per_km)

    gdist = np.maximum(0.0, df["grid_dist_m"].fillna(5000.0).astype(float).to_numpy())
    spare = df["spare_kw"].fillna(0.0).astype(float).to_numpy()

    is_ug = np.isin(region_types, ["metro", "urban"])
    line_rate = np.where(is_ug, per_km_ug, per_km_over)

    # Sites <=150 m from substation/transformer with sufficient spare_kw avoid heavy line extension
    has_spare_near = (gdist <= 150.0) & (spare >= ref_kw)
    ext_km = np.where(has_spare_near, 0.0, gdist / 1000.0)
    total_cost = np.where(
        has_spare_near,
        float(bench.upstream_station_upgrade_inr.up_to_50_kw) * 0.25,
        up_cost + ext_km * line_rate,
    )

    tiers = np.where(
        has_spare_near,
        "tier_0_existing_spare",
        np.where(
            gdist <= 500.0,
            "tier_1_nearby_11kv",
            np.where(gdist <= 2000.0, "tier_2_substation_ext", "tier_3_long_feeder"),
        ),
    )
    return np.round(total_cost, 2), tiers


def build_exclusion_reason(df: pd.DataFrame) -> list[str | None]:
    """Evaluate Phase 1 hard-filter flags without dropping rows."""
    reasons: list[str | None] = []
    for r in df[
        [
            "is_in_india",
            "is_near_road",
            "is_not_duplicate_of_station",
            "grid_reachable",
            "land_type_ok",
        ]
    ].itertuples(index=False):
        parts: list[str] = []
        if not bool(r.is_in_india):
            parts.append("OUTSIDE_INDIA")
        if not bool(r.is_near_road):
            parts.append("TOO_FAR_FROM_ROAD")
        if not bool(r.is_not_duplicate_of_station):
            parts.append("NEAR_EXISTING_STATION")
        # Note: sparse OSM HV substation distance (`not grid_reachable`) penalizes `grid_readiness`
        # and marks `needs_manual_check=true`, without disqualifying road-adjacent rural/eastern sites.
        if not bool(r.land_type_ok):
            parts.append("LAND_TYPE_RESTRICTED")
        reasons.append("; ".join(parts) if parts else None)
    return reasons


def _train_and_score_operator_prior(
    df: pd.DataFrame, policy: PolicyRecsysConfig
) -> tuple[np.ndarray, float | None, float | None]:
    """Train leakage-free LightGBM presence-only prior using H3 res-4 spatial block CV."""
    op_cfg = policy.scoring_v2.operator_prior
    if not op_cfg.enabled:
        return np.zeros(len(df), dtype=np.float64), None, None

    # Positives: candidates within 100 m of an active station (station-occupied parcels)
    # Negatives: sample in same districts strictly > 300 m from any station
    pos_mask = df["dist_to_existing_station_m"].astype(float).to_numpy() <= 100.0
    neg_pool_mask = df["dist_to_existing_station_m"].astype(float).to_numpy() > 300.0
    pos_idx = np.flatnonzero(pos_mask)
    neg_idx_all = np.flatnonzero(neg_pool_mask)

    if len(pos_idx) < 200 or len(neg_idx_all) < 400:
        return np.full(len(df), 0.5, dtype=np.float64), None, None

    rng = np.random.default_rng(int(op_cfg.random_seed))
    n_neg = min(len(neg_idx_all), int(op_cfg.n_background_per_positive) * len(pos_idx))
    neg_idx = rng.choice(neg_idx_all, size=n_neg, replace=False)

    # Leakage-free spatial features only (NO station distances, NO policy gaps, NO IDs)
    feat_df = pd.DataFrame(
        {
            "pop_density": np.log1p(np.maximum(0.0, df["pop_density"].astype(float).to_numpy())),
            "nightlights": np.log1p(np.maximum(0.0, df["nightlights"].astype(float).to_numpy())),
            "nearest_toll_km": df["nearest_toll_km"].astype(float).to_numpy(),
            "traffic_proxy": np.log1p(
                np.maximum(0.0, df["traffic_proxy"].astype(float).to_numpy())
            ),
            "grid_dist_m": np.log1p(np.maximum(0.0, df["grid_dist_m"].astype(float).to_numpy())),
            "dist_to_road_m": np.log1p(
                np.maximum(0.0, df["dist_to_road_m"].astype(float).to_numpy())
            ),
            "road_class_code": pd.Categorical(df["road_class"].fillna("unknown")).codes.astype(
                float
            ),
            "poi_type_code": pd.Categorical(df["poi_type"].fillna("other")).codes.astype(float),
        }
    )

    train_indices = np.concatenate([pos_idx, neg_idx])
    y_train = np.concatenate([np.ones(len(pos_idx)), np.zeros(len(neg_idx))]).astype(int)
    x_train = feat_df.iloc[train_indices]

    # Spatial block groups using H3 res-4 parent cells (~22 km blocks)
    h3_res_block = int(op_cfg.spatial_block_h3_res)
    blocks = np.array(
        [h3.cell_to_parent(str(h), h3_res_block) for h in df["h3_r8"].iloc[train_indices]],
        dtype=object,
    )
    gkf = GroupKFold(n_splits=5)
    oof_preds = np.zeros(len(train_indices), dtype=np.float64)

    def _make_clf() -> lgb.LGBMClassifier:
        return lgb.LGBMClassifier(
            n_estimators=140,
            learning_rate=0.06,
            num_leaves=31,
            max_depth=6,
            subsample=0.8,
            colsample_bytree=0.8,
            random_state=int(op_cfg.random_seed),
            n_jobs=-1,
            verbose=-1,
        )

    for tr_i, va_i in gkf.split(x_train, y_train, groups=blocks):
        clf = _make_clf()
        clf.fit(x_train.iloc[tr_i], y_train[tr_i])
        proba_va = np.asarray(clf.predict_proba(x_train.iloc[va_i]), dtype=np.float64)
        oof_preds[va_i] = proba_va[:, 1]

    cv_auc = float(roc_auc_score(y_train, oof_preds))
    cv_brier = float(brier_score_loss(y_train, oof_preds))

    full_clf = _make_clf()
    full_clf.fit(x_train, y_train)
    all_probs = np.asarray(full_clf.predict_proba(feat_df), dtype=np.float64)[:, 1]
    return np.clip(all_probs, 0.0, 1.0), round(cv_auc, 4), round(cv_brier, 4)


def score_candidate_monotonic(
    *,
    raw_components: dict[str, float],
    clip_bounds: dict[str, tuple[float, float]],
    weights: dict[str, float],
) -> tuple[float, dict[str, float]]:
    """Deterministic single-candidate scorer preserving monotonicity with fixed clip_bounds."""
    scaled: dict[str, float] = {}
    score_val = 0.0
    for k, w in weights.items():
        raw_v = float(raw_components.get(k, 0.0))
        lo, hi = clip_bounds.get(k, (0.0, 1.0))
        if hi - lo <= 1e-12:
            sc_v = 1.0 if raw_v > 0.0 and hi > 0.0 else 0.0
        else:
            sc_v = float(np.clip((raw_v - lo) / (hi - lo), 0.0, 1.0))
        scaled[k] = round(sc_v, 6)
        score_val += float(w) * sc_v
    return round(float(np.clip(score_val, 0.0, 1.0)), 6), scaled


def _compute_policy_gap_closure(engine: Engine, policy: PolicyRecsysConfig) -> np.ndarray:
    """Use PostGIS GIST spatial joins against core.policy_gaps to quantify each candidate's policy gap closure."""
    snap_deg = float(policy.scoring_v2.catchment_radius_km.policy_gap_snap_m) / 111000.0
    sql = text(
        """
        SELECT
            c.candidate_id,
            EXISTS (
                SELECT 1 FROM core.policy_gaps pg
                WHERE pg.type = 'urban_grid'
                  AND pg.state_id = c.state_id
                  AND ST_Intersects(pg.geom, c.geom)
            ) AS closes_urban,
            EXISTS (
                SELECT 1 FROM core.policy_gaps pg
                WHERE pg.type = 'highway_spacing'
                  AND pg.state_id = c.state_id
                  AND ST_DWithin(pg.geom, c.geom, :snap_deg)
            ) AS closes_hwy,
            EXISTS (
                SELECT 1 FROM core.policy_gaps pg
                WHERE pg.type = 'hdv_spacing'
                  AND pg.state_id = c.state_id
                  AND ST_DWithin(pg.geom, c.geom, :snap_deg)
            ) AS closes_hdv
        FROM core.candidate_sites_v2 c
        ORDER BY c.candidate_id;
        """
    )
    with engine.connect() as conn:
        rows = conn.execute(sql, {"snap_deg": snap_deg}).fetchall()
    out: dict[str, tuple[bool, bool, bool]] = {
        str(r[0]): (bool(r[1]), bool(r[2]), bool(r[3])) for r in rows
    }
    return np.array([out.get(cid, (False, False, False)) for cid in sorted(out)], dtype=bool)


def _write_ahp_and_weights_doc(
    *,
    summary: SiteScoringSummary,
    w_cfg: ScoringWeightsV2Config,
    entropy_by_reg: dict[str, dict[str, float]],
    ahp_by_reg: dict[str, dict[str, float]],
    out_path: Path,
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    criteria = w_cfg.scoring_criteria_v2
    lines = [
        "# Phase 4 Site Scoring v2: AHP Pairwise Matrices, Entropy Weights & Prior Calibration",
        "",
        f"- **Runtime:** `{summary.runtime_seconds:.2f} s`",
        f"- **Scored rows (`core.site_scores`):** `{summary.total_scored_rows:,}` across horizons `{summary.horizon_years}` (`{summary.candidates_per_horizon:,}` candidates/horizon)",
        f"- **Eligible vs Excluded (latest horizon):** `{summary.eligible_count:,}` eligible | `{summary.excluded_count:,}` excluded (`{summary.exclusion_breakdown}`)",
        f"- **Optional `operator_prior` (LightGBM, H3 res-4 Spatial Block 5-Fold CV):** Out-of-fold ROC-AUC = `{summary.prior_cv_auc}`, Brier score = `{summary.prior_cv_brier}` *(reveals historical operator siting preference only — explicitly NOT commercial profitability or success; weight capped at `{w_cfg.scoring_blend.operator_prior_weight:.2f}`)*.",
        "",
        "## 1. Regional Weight Breakdown (60% AHP + 40% Entropy + 0.10 Operator Prior)",
        "",
    ]

    for reg in ("metro", "urban", "rural", "highway"):
        cr = summary.ahp_cr_by_region.get(reg, 0.0)
        lines.extend(
            [
                f"### Region Type: `{reg}` (AHP Consistency Ratio `CR = {cr:.4f}` < `0.10`)",
                "",
                "| Criterion | AHP Weight | Shannon Entropy Weight | Final Blended Weight |",
                "|---|---:|---:|---:|",
            ]
        )
        for c in criteria:
            lines.append(
                f"| `{c}` | {ahp_by_reg[reg][c]:.4f} | {entropy_by_reg[reg][c]:.4f} | {summary.blended_weights_by_region[reg][c]:.4f} |"
            )
        lines.append(
            f"| `operator_prior` | — | — | {summary.blended_weights_by_region[reg]['operator_prior']:.4f} |"
        )
        lines.append("")
        lines.append(f"**AHP Pairwise Matrix (`{reg}`):**")
        lines.append("")
        hdr = "| Criterion | " + " | ".join(f"`{c[:8]}`" for c in criteria) + " |"
        sep = "|---|" + "|".join("---:" for _ in criteria) + "|"
        lines.append(hdr)
        lines.append(sep)
        mat = w_cfg.ahp_pairwise_matrices[reg]
        for r_idx, c_name in enumerate(criteria):
            row_vals = " | ".join(f"{float(v):.2f}" for v in mat[r_idx])
            lines.append(f"| `{c_name}` | {row_vals} |")
        lines.append("")

    out_path.write_text("\n".join(lines), encoding="utf-8")


def _update_weights_yaml_computed(
    blended_by_reg: dict[str, dict[str, float]],
    *,
    weights_path: Path,
) -> None:
    """Persist computed blended regional weights into `config/weights.yaml` preserving comments above it."""
    txt = weights_path.read_text(encoding="utf-8")
    marker = "region_scoring_weights:"
    idx = txt.find(marker)
    if idx < 0:
        return
    prefix = txt[:idx].rstrip() + "\n\n"
    lines = ["region_scoring_weights:"]
    for reg in ("metro", "urban", "rural", "highway"):
        vec = {k: round(float(v), 4) for k, v in blended_by_reg[reg].items()}
        diff = round(1.0 - sum(vec.values()), 4)
        if abs(diff) > 0:
            vec["demand_served_potential"] = round(vec["demand_served_potential"] + diff, 4)
        lines.append(f"  {reg}:")
        for k, val in vec.items():
            lines.append(f"    {k}: {val:.4f} # UNVERIFIED (AHP+Entropy computed)")
    lines.append("")
    weights_path.write_text(prefix + "\n".join(lines), encoding="utf-8")


def build_site_scores(
    *,
    engine: Engine | None = None,
    policy: PolicyRecsysConfig | None = None,
    weights_cfg: ScoringWeightsV2Config | None = None,
    horizon_years: list[int] | None = None,
    ahp_doc_path: Path | None = None,
    update_weights_config: bool = True,
    batch_size: int = 25000,
) -> SiteScoringSummary:
    """Compute explainable v2 site scores, AHP+Entropy weights, hard filters & LightGBM prior across all candidates."""
    t0 = time.perf_counter()
    eng = engine or get_engine()
    pol = policy or load_recsys_policy()
    w_cfg = weights_cfg or load_scoring_weights_v2()
    horizons = horizon_years or [2027, int(pol.scoring_v2.default_horizon_year)]
    out_doc = ahp_doc_path or (REPO_ROOT / "docs" / "recsys_ahp_and_weights.md")

    # 1. Load full candidate universe v2 sorted deterministically by candidate_id
    with eng.connect() as conn:
        c_rows = (
            conn.execute(
                text(
                    """
                    SELECT
                        candidate_id, state_id, district_id, h3_r8,
                        lat, lon, poi_type, poi_name, corridor_ref,
                        grid_dist_m, spare_kw, nearest_toll_km, traffic_proxy,
                        pop_density, nightlights, road_class, dist_to_road_m,
                        dist_to_existing_station_m,
                        is_in_india, is_near_road, is_not_duplicate_of_station,
                        grid_reachable, land_type_ok
                    FROM core.candidate_sites_v2
                    ORDER BY candidate_id;
                    """
                )
            )
            .mappings()
            .fetchall()
        )
    df = pd.DataFrame([dict(r) for r in c_rows])
    if df.empty:
        raise RuntimeError("core.candidate_sites_v2 is empty; run Phase 1 first.")
    n_c = len(df)

    # 2. Classify region type + hard filters + grid cost + static component scores
    region_types = classify_region_types(df, pol)
    df["region_type"] = region_types
    exclusion_reasons = build_exclusion_reason(df)
    grid_cost_inr, grid_tiers = compute_grid_upgrade_cost_and_tier(df, region_types, pol)

    # Static spatial policy gap flags via PostGIS GIST join
    snap_deg = float(pol.scoring_v2.catchment_radius_km.policy_gap_snap_m) / 111000.0
    with eng.connect() as conn:
        pg_flags = conn.execute(
            text(
                """
                SELECT
                    c.candidate_id,
                    EXISTS (
                        SELECT 1 FROM core.policy_gaps pg
                        WHERE pg.type = 'urban_grid' AND pg.state_id = c.state_id AND ST_Intersects(pg.geom, c.geom)
                    ) AS closes_urban,
                    EXISTS (
                        SELECT 1 FROM core.policy_gaps pg
                        WHERE pg.type = 'highway_spacing' AND pg.state_id = c.state_id AND ST_DWithin(pg.geom, c.geom, :snap_deg)
                    ) AS closes_hwy,
                    EXISTS (
                        SELECT 1 FROM core.policy_gaps pg
                        WHERE pg.type = 'hdv_spacing' AND pg.state_id = c.state_id AND ST_DWithin(pg.geom, c.geom, :snap_deg)
                    ) AS closes_hdv
                FROM core.candidate_sites_v2 c
                ORDER BY c.candidate_id;
                """
            ),
            {"snap_deg": snap_deg},
        ).fetchall()

    closes_urb = np.array([bool(r[1]) for r in pg_flags], dtype=bool)
    closes_hwy = np.array([bool(r[2]) for r in pg_flags], dtype=bool)
    closes_hdv = np.array([bool(r[3]) for r in pg_flags], dtype=bool)
    raw_policy_gap = np.where(
        closes_urb & (closes_hwy | closes_hdv),
        1.0,
        np.where(
            closes_hwy,
            0.85,
            np.where(closes_urb, 0.75, np.where(closes_hdv, 0.65, 0.0)),
        ),
    )

    # Static traffic, dwell, grid_readiness, accessibility
    trf_pcu = np.maximum(0.0, df["traffic_proxy"].fillna(0.0).astype(float).to_numpy())
    toll_km = np.maximum(0.0, df["nearest_toll_km"].fillna(80.0).astype(float).to_numpy())
    raw_traffic = np.log1p(trf_pcu) / (1.0 + toll_km / 25.0)

    dwell_map = pol.scoring_v2.dwell_suitability_by_poi
    raw_dwell = np.array(
        [float(dwell_map.get(str(pt), 0.50)) for pt in df["poi_type"]], dtype=np.float64
    )

    spare_kw = np.maximum(0.0, df["spare_kw"].fillna(0.0).astype(float).to_numpy())
    raw_grid = 0.25 * np.minimum(1.0, spare_kw / 120.0) + 0.75 / (1.0 + grid_cost_inr / 2_000_000.0)

    rc_map = pol.scoring_v2.road_class_scores
    d_road = np.maximum(0.0, df["dist_to_road_m"].fillna(500.0).astype(float).to_numpy())
    rc_scores = np.array(
        [float(rc_map.get(str(rc), rc_map.get("default", 0.5))) for rc in df["road_class"]],
        dtype=np.float64,
    )
    raw_access = 0.60 * (1.0 / (1.0 + d_road / 150.0)) + 0.40 * rc_scores

    # 3. Optional LightGBM presence-only operator prior (H3 res-4 spatial block CV)
    op_prior, cv_auc, cv_brier = _train_and_score_operator_prior(df, pol)

    # Candidate coordinates in EPSG:7755 once
    cx, cy = WGS84_TO_LCC.transform(df["lon"].to_numpy(), df["lat"].to_numpy())
    c_xy = np.column_stack([cx, cy])
    c_tree = cKDTree(c_xy)

    criteria = w_cfg.scoring_criteria_v2
    blend = w_cfg.scoring_blend
    low_q = float(pol.scoring_v2.robust_scaling.lower_quantile)
    high_q = float(pol.scoring_v2.robust_scaling.upper_quantile)

    # Pre-compute AHP weights per region type
    ahp_by_reg: dict[str, dict[str, float]] = {}
    ahp_cr_by_reg: dict[str, float] = {}
    for reg, mat in w_cfg.ahp_pairwise_matrices.items():
        w_ahp, cr = compute_ahp_weights(mat)
        if cr > float(blend.ahp_max_consistency_ratio):
            raise ValueError(f"AHP matrix for '{reg}' has CR={cr:.4f} > max CR")
        ahp_cr_by_reg[reg] = round(cr, 4)
        ahp_by_reg[reg] = {c: float(w_ahp[i]) for i, c in enumerate(criteria)}

    # 4. Score every horizon year cleanly
    all_score_records: list[dict[str, Any]] = []
    entropy_latest: dict[str, dict[str, float]] = {}
    blended_latest: dict[str, dict[str, float]] = {}

    for yr in horizons:
        with eng.connect() as conn:
            g_rows = (
                conn.execute(
                    text(
                        """
                        SELECT ST_Y(geom) AS lat, ST_X(geom) AS lon,
                               demand::double precision AS demand,
                               gap_score::double precision AS gap_score
                        FROM core.gap_hex
                        WHERE horizon_year = :yr;
                        """
                    ),
                    {"yr": int(yr)},
                )
                .mappings()
                .fetchall()
            )
            cs_rows = (
                conn.execute(
                    text(
                        """
                        SELECT ST_Y(ST_PointOnSurface(geom)) AS lat,
                               ST_X(ST_PointOnSurface(geom)) AS lon,
                               kwh_day::double precision AS kwh_day
                        FROM core.demand_corridor_seg
                        WHERE horizon_year = :yr;
                        """
                    ),
                    {"yr": int(yr)},
                )
                .mappings()
                .fetchall()
            )

        gdf = pd.DataFrame([dict(r) for r in g_rows])
        raw_demand = np.zeros(n_c, dtype=np.float64)
        raw_gap = np.zeros(n_c, dtype=np.float64)

        if not gdf.empty:
            gx, gy = WGS84_TO_LCC.transform(gdf["lon"].to_numpy(), gdf["lat"].to_numpy())
            g_tree = cKDTree(np.column_stack([gx, gy]))
            g_dem = gdf["demand"].to_numpy(dtype=np.float64)
            g_gap = gdf["gap_score"].to_numpy(dtype=np.float64)

            is_hw = region_types == "highway"
            urb_r = float(pol.scoring_v2.catchment_radius_km.urban_demand_km) * 1000.0
            hw_r = float(pol.scoring_v2.catchment_radius_km.highway_demand_km) * 1000.0

            for sub_mask, rad_m in ((~is_hw, urb_r), (is_hw, hw_r)):
                c_indices = np.flatnonzero(sub_mask)
                if len(c_indices) == 0:
                    continue
                sub_tree = cKDTree(c_xy[c_indices])
                hits = sub_tree.query_ball_tree(g_tree, r=rad_m)
                for local_i, g_list in enumerate(hits):
                    ci = c_indices[local_i]
                    if not g_list:
                        continue
                    dx = gx[g_list] - cx[ci]
                    dy = gy[g_list] - cy[ci]
                    dists = np.hypot(dx, dy)
                    w_d = np.maximum(0.0, 1.0 - dists / rad_m)
                    dem_w = g_dem[g_list] * w_d
                    d_sum = float(dem_w.sum())
                    raw_demand[ci] = d_sum
                    if d_sum > 1e-6:
                        raw_gap[ci] = float(np.sum(dem_w * g_gap[g_list]) / d_sum) * float(
                            np.log1p(d_sum)
                        )

        # Add nearby highway corridor segment demand into highway candidates' demand potential
        cdf = pd.DataFrame([dict(r) for r in cs_rows])
        if not cdf.empty:
            sx, sy = WGS84_TO_LCC.transform(cdf["lon"].to_numpy(), cdf["lat"].to_numpy())
            s_tree = cKDTree(np.column_stack([sx, sy]))
            s_kwh = cdf["kwh_day"].to_numpy(dtype=np.float64)
            hits_hw = c_tree.query_ball_tree(s_tree, r=5000.0)
            for ci, s_list in enumerate(hits_hw):
                if s_list and region_types[ci] == "highway":
                    raw_demand[ci] += float(np.sum(s_kwh[s_list]))

        raw_mat = np.column_stack(
            [
                raw_demand,
                raw_gap,
                raw_policy_gap,
                raw_traffic,
                raw_dwell,
                raw_grid,
                raw_access,
            ]
        )

        # Percentile-clip scaling WITHIN each region_type -> compute entropy weights -> blend w_final
        scaled_mat = np.zeros_like(raw_mat, dtype=np.float64)
        reg_weights: dict[str, dict[str, float]] = {}
        reg_entropy: dict[str, dict[str, float]] = {}

        for reg in ("metro", "urban", "rural", "highway"):
            rmask = region_types == reg
            if not np.any(rmask):
                reg_entropy[reg] = {c: 1.0 / len(criteria) for c in criteria}
                reg_weights[reg] = {
                    c: ahp_by_reg[reg][c] * (1.0 - float(blend.operator_prior_weight))
                    for c in criteria
                }
                reg_weights[reg]["operator_prior"] = float(blend.operator_prior_weight)
                continue

            for col_i in range(len(criteria)):
                # policy_gap_closed & dwell_suitability are already [0, 1] physical scores -> keep exact bounds when crisp
                if col_i in (2, 4):
                    scaled_mat[rmask, col_i] = np.clip(raw_mat[rmask, col_i], 0.0, 1.0)
                else:
                    sc_vals, _, _ = robust_percentile_scale(
                        raw_mat[rmask, col_i], low_q=low_q, high_q=high_q
                    )
                    scaled_mat[rmask, col_i] = sc_vals

            w_ent = compute_entropy_weights(scaled_mat[rmask])
            reg_entropy[reg] = {c: round(float(w_ent[i]), 6) for i, c in enumerate(criteria)}

            prior_w = min(
                float(blend.operator_prior_weight),
                float(pol.scoring_v2.operator_prior.max_weight),
            )
            base_scale = 1.0 - prior_w
            w_vec: dict[str, float] = {}
            for i, c in enumerate(criteria):
                w_mix = float(blend.ahp_weight_share) * ahp_by_reg[reg][c] + float(
                    blend.entropy_weight_share
                ) * float(w_ent[i])
                w_vec[c] = round(w_mix * base_scale, 6)
            w_vec["operator_prior"] = round(prior_w, 6)
            reg_weights[reg] = w_vec

        entropy_latest = reg_entropy
        blended_latest = reg_weights

        # Final deterministic scores + top-3 plain-English reason codes per site
        all_weights_cols = criteria + ["operator_prior"]
        full_mat = np.column_stack([scaled_mat, op_prior])
        w_per_row = np.zeros((n_c, len(all_weights_cols)), dtype=np.float64)
        for reg, wv in reg_weights.items():
            rmask = region_types == reg
            w_arr = np.array([wv[c] for c in all_weights_cols], dtype=np.float64)
            w_per_row[rmask] = w_arr

        contrib = full_mat * w_per_row
        total_scores = np.clip(contrib.sum(axis=1), 0.0, 1.0)

        # Compute within-state eligible ranking cleanly
        df_tmp = pd.DataFrame(
            {
                "idx": np.arange(n_c),
                "state_id": df["state_id"].astype(str),
                "eligible": [er is None for er in exclusion_reasons],
                "score": total_scores,
            }
        )
        elig_ranks = np.full(n_c, None, dtype=object)
        elig_df = df_tmp[df_tmp["eligible"]].sort_values(
            ["state_id", "score", "idx"], ascending=[True, False, True]
        )
        elig_df["rk"] = elig_df.groupby("state_id", sort=False).cumcount() + 1
        for r in elig_df.itertuples(index=False):
            elig_ranks[int(r.idx)] = int(r.rk)

        for i in range(n_c):
            top3_idx = np.argsort(-contrib[i])[:3]
            reasons_txt: list[str] = []
            for ci_col in top3_idx:
                cname = all_weights_cols[int(ci_col)]
                base_lbl = REASON_LABELS.get(cname, cname)
                if cname == "demand_served_potential":
                    reasons_txt.append(f"{base_lbl} ({raw_demand[i]:,.0f} kWh/day catchment)")
                elif cname == "policy_gap_closed" and closes_hwy[i]:
                    reasons_txt.append("Closes >25 km highway spacing gap")
                elif cname == "policy_gap_closed" and closes_urb[i]:
                    reasons_txt.append("Covers unserved urban 3x3 km grid cell")
                elif cname == "policy_gap_closed" and closes_hdv[i]:
                    reasons_txt.append("Closes >100 km heavy-duty corridor gap")
                elif cname == "grid_readiness":
                    gd = float(df["grid_dist_m"].iloc[i] or 0.0)
                    reasons_txt.append(f"Grid asset within {gd:,.0f} m ({grid_tiers[i]})")
                elif cname == "traffic_exposure" and trf_pcu[i] > 0:
                    reasons_txt.append(f"{base_lbl} ({trf_pcu[i]:,.0f} daily PCU)")
                else:
                    reasons_txt.append(base_lbl)

            comp_dict = {
                cname: round(float(full_mat[i, k]), 4) for k, cname in enumerate(all_weights_cols)
            }
            all_score_records.append(
                {
                    "candidate_id": str(df["candidate_id"].iloc[i]),
                    "horizon_year": int(yr),
                    "region_type": str(region_types[i]),
                    "score": round(float(total_scores[i]), 6),
                    "components": json.dumps(comp_dict),
                    "reason_codes": json.dumps(reasons_txt),
                    "exclusion_reason": exclusion_reasons[i],
                    "operator_prior": round(float(op_prior[i]), 4),
                    "grid_tier": str(grid_tiers[i]),
                    "grid_upgrade_cost_inr": float(grid_cost_inr[i]),
                    "score_rank_in_state": elig_ranks[i],
                }
            )

    with eng.begin() as conn:
        conn.execute(text("TRUNCATE TABLE core.site_scores;"))
        ins_sql = text(
            """
            INSERT INTO core.site_scores (
                candidate_id, horizon_year, region_type, score, components,
                reason_codes, exclusion_reason, operator_prior,
                grid_tier, grid_upgrade_cost_inr, score_rank_in_state
            )
            VALUES (
                :candidate_id, :horizon_year, :region_type, :score,
                CAST(:components AS jsonb), CAST(:reason_codes AS jsonb),
                :exclusion_reason, :operator_prior,
                :grid_tier, :grid_upgrade_cost_inr, :score_rank_in_state
            );
            """
        )
        for start in range(0, len(all_score_records), batch_size):
            conn.execute(ins_sql, all_score_records[start : start + batch_size])
        conn.execute(text("ANALYZE core.site_scores;"))

    if update_weights_config:
        _update_weights_yaml_computed(
            blended_latest, weights_path=REPO_ROOT / "config" / "weights.yaml"
        )

    excl_break: dict[str, int] = {}
    for er in exclusion_reasons:
        if er:
            for part in er.split("; "):
                excl_break[part] = excl_break.get(part, 0) + 1
    reg_cnts = {str(k): int(v) for k, v in pd.Series(region_types).value_counts().items()}
    elig_cnt = sum(1 for er in exclusion_reasons if er is None)

    summary = SiteScoringSummary(
        horizon_years=horizons,
        total_scored_rows=len(all_score_records),
        candidates_per_horizon=n_c,
        eligible_count=elig_cnt,
        excluded_count=n_c - elig_cnt,
        exclusion_breakdown=excl_break,
        region_counts=reg_cnts,
        ahp_cr_by_region=ahp_cr_by_reg,
        blended_weights_by_region=blended_latest,
        prior_cv_auc=cv_auc,
        prior_cv_brier=cv_brier,
        runtime_seconds=round(time.perf_counter() - t0, 2),
        ahp_doc_path=str(out_doc),
    )
    _write_ahp_and_weights_doc(
        summary=summary,
        w_cfg=w_cfg,
        entropy_by_reg=entropy_latest,
        ahp_by_reg=ahp_by_reg,
        out_path=out_doc,
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score all candidate_sites_v2 rows (Phase 4)")
    parser.add_argument(
        "--horizons",
        default="2027,2030",
        help="Comma-separated horizon years (default: 2027,2030).",
    )
    args = parser.parse_args(argv)
    hrs = [int(x.strip()) for x in str(args.horizons).split(",") if x.strip()]
    res = build_site_scores(horizon_years=hrs)
    print(json.dumps(res.__dict__, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
