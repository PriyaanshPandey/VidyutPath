"""State, district, and spatial point-in-polygon admin resolvers (Phase 2)."""

from __future__ import annotations

from rapidfuzz import fuzz
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine
from pipeline.transform.name_normaliser import normalise_name


def resolve_state(
    text_input: str | None,
    *,
    engine: Engine | None = None,
    fuzzy_cutoff: float = 80.0,
) -> tuple[str | None, float, str]:
    """Resolve free-text state name or code to (state_id, confidence, method)."""
    if text_input is None or not str(text_input).strip():
        return None, 0.0, "empty"

    raw_s = str(text_input).strip()
    raw_lower = " ".join(raw_s.lower().replace("&", " and ").replace("-", " ").split())
    norm = normalise_name(raw_s)
    eng = engine or get_engine()

    with eng.connect() as conn:
        states = conn.execute(text("SELECT state_id, name, code FROM core.states;")).fetchall()
        aliases = conn.execute(
            text(
                "SELECT alias_text_normalised, entity_id, source "
                "FROM core.name_aliases WHERE entity_type = 'state';"
            )
        ).fetchall()

    # 1. Exact canonical name or ISO code
    for sid, name, code in states:
        if raw_s.lower() == str(name).lower() or raw_s.upper() == str(code).upper():
            return str(sid), 1.0, "exact"

    # 2. Normalised match against canonical state names
    if norm:
        for sid, name, _ in states:
            if norm == normalise_name(str(name)):
                return str(sid), 0.99, "normalised"

    # 3. Alias table lookup (checks both normalised and raw-lowered input)
    alias_lookup: dict[str, tuple[str, str]] = {}
    for alias_txt, ent_id, src in aliases:
        alias_lookup.setdefault(str(alias_txt), (str(ent_id), str(src)))
    for probe in (norm, raw_lower):
        if probe and probe in alias_lookup:
            ent_id, src = alias_lookup[probe]
            return ent_id, 0.96, f"alias:{src}"

    # 4. Fuzzy match across canonical names + aliases
    candidates: list[tuple[str, str, str]] = [
        (normalise_name(str(name)), str(sid), "fuzzy") for sid, name, _ in states
    ] + [(str(alias_txt), str(ent_id), "fuzzy_alias") for alias_txt, ent_id, _ in aliases]

    best_score = 0.0
    best_hit: tuple[str, str] | None = None
    probe_txt = norm or raw_lower
    for cand_txt, sid, meth in candidates:
        if not cand_txt:
            continue
        score = float(fuzz.token_sort_ratio(probe_txt, cand_txt))
        if score > best_score:
            best_score = score
            best_hit = (sid, meth)

    if best_hit is not None and best_score >= fuzzy_cutoff:
        return best_hit[0], round(best_score / 100.0, 4), best_hit[1]

    return None, 0.0, "unmatched"


def resolve_district(
    text_input: str | None,
    state_id: str | None = None,
    *,
    engine: Engine | None = None,
    fuzzy_cutoff: float = 80.0,
) -> tuple[str | None, float, str]:
    """Resolve district name within state_id (or nationally if unambiguous) -> (district_id, confidence, method)."""
    if text_input is None or not str(text_input).strip():
        return None, 0.0, "empty"

    raw_s = str(text_input).strip()
    raw_lower = " ".join(raw_s.lower().replace("&", " and ").replace("-", " ").split())
    norm = normalise_name(raw_s)
    eng = engine or get_engine()

    with eng.connect() as conn:
        if state_id:
            districts = conn.execute(
                text(
                    "SELECT district_id, name, state_id FROM core.districts WHERE state_id = :sid;"
                ),
                {"sid": state_id},
            ).fetchall()
            aliases = conn.execute(
                text(
                    "SELECT alias_text_normalised, entity_id, source "
                    "FROM core.name_aliases "
                    "WHERE entity_type = 'district' AND state_id = :sid;"
                ),
                {"sid": state_id},
            ).fetchall()
        else:
            districts = conn.execute(
                text("SELECT district_id, name, state_id FROM core.districts;")
            ).fetchall()
            aliases = conn.execute(
                text(
                    "SELECT alias_text_normalised, entity_id, source "
                    "FROM core.name_aliases WHERE entity_type = 'district';"
                )
            ).fetchall()

    # 1. Exact canonical district name
    exact = [str(did) for did, name, _ in districts if raw_s.lower() == str(name).lower()]
    if len(exact) == 1:
        return exact[0], 1.0, "exact"

    # 2. Normalised canonical district match
    if norm:
        norm_hits = [str(did) for did, name, _ in districts if norm == normalise_name(str(name))]
        if len(norm_hits) == 1:
            return norm_hits[0], 0.99, "normalised"

    # 3. Alias table lookup
    alias_matches: list[tuple[str, str]] = []
    for alias_txt, ent_id, src in aliases:
        if str(alias_txt) in {norm, raw_lower}:
            alias_matches.append((str(ent_id), str(src)))
    unique_ent = {m[0] for m in alias_matches}
    if len(unique_ent) == 1:
        ent_id, src = alias_matches[0]
        return ent_id, 0.96, f"alias:{src}"

    # 4. Fuzzy match (prefer highest token_sort_ratio, tie-break with token_set_ratio)
    probe_txt = norm or raw_lower
    candidates: list[tuple[str, str, str]] = [
        (normalise_name(str(name)), str(did), "fuzzy") for did, name, _ in districts
    ] + [(str(alias_txt), str(ent_id), "fuzzy_alias") for alias_txt, ent_id, _ in aliases]

    best_key = (0.0, 0.0)
    best_hit: tuple[str, str] | None = None
    for cand_txt, did, meth in candidates:
        if not cand_txt:
            continue
        tsort = float(fuzz.token_sort_ratio(probe_txt, cand_txt))
        tset = float(fuzz.token_set_ratio(probe_txt, cand_txt))
        # Use weighted blend so mild misspellings score well while avoiding false subset hijacks
        combined = max(tsort, 0.65 * tsort + 0.35 * tset)
        key = (combined, tsort)
        if key > best_key:
            best_key = key
            best_hit = (did, meth)

    if best_hit is not None and best_key[0] >= fuzzy_cutoff:
        return best_hit[0], round(min(best_key[0], 99.0) / 100.0, 4), best_hit[1]

    return None, 0.0, "unmatched"


def resolve_state_from_point(
    lat: float,
    lon: float,
    *,
    engine: Engine | None = None,
) -> str | None:
    """Spatial fallback: resolve state_id containing (lat, lon) via PostGIS ST_Contains."""
    eng = engine or get_engine()
    with eng.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT state_id
                FROM core.states
                WHERE ST_Contains(geom, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326))
                LIMIT 1;
                """
            ),
            {"lat": float(lat), "lon": float(lon)},
        ).fetchone()
    return str(row[0]) if row else None


def resolve_district_from_point(
    lat: float,
    lon: float,
    *,
    engine: Engine | None = None,
) -> tuple[str | None, str | None]:
    """Spatial helper: resolve (district_id, state_id) containing (lat, lon) via ST_Contains."""
    eng = engine or get_engine()
    with eng.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT district_id, state_id
                FROM core.districts
                WHERE ST_Contains(geom, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326))
                LIMIT 1;
                """
            ),
            {"lat": float(lat), "lon": float(lon)},
        ).fetchone()
    if not row:
        return None, None
    return str(row[0]), str(row[1])
