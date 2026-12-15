"""Idempotent seed for core.vehicle_class_map from VAHAN B3 (ev_state_totals.csv) class codes.

All rows are inserted with verified=False until manually confirmed (Hard Rule 6).
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine


@dataclass(frozen=True)
class VehicleClassGuess:
    code: str
    category: str
    description: str


# All 19 VAHAN summary vehicle class codes observed in EV-Population/vahan/ev_state_totals.csv.
# Every mapping is a best-guess placeholder and MUST remain verified=False until domain review.
VEHICLE_CLASS_GUESSES: tuple[VehicleClassGuess, ...] = (
    VehicleClassGuess("2-3N", "OTHER", "2/3-wheeler non-transport combi (unverified)"),
    VehicleClassGuess("2-3T", "OTHER", "2/3-wheeler transport combi (unverified)"),
    VehicleClassGuess("2WIC", "2W", "Two-wheeler invalid carriage (unverified)"),
    VehicleClassGuess("2WN", "2W", "Two-wheeler non-transport (unverified)"),
    VehicleClassGuess("2WT", "2W", "Two-wheeler transport (unverified)"),
    VehicleClassGuess("3WIC", "3W", "Three-wheeler invalid carriage (unverified)"),
    VehicleClassGuess("3WN", "3W", "Three-wheeler non-transport (unverified)"),
    VehicleClassGuess("3WT", "3W", "Three-wheeler transport / e-rickshaw (unverified)"),
    VehicleClassGuess("4WIC", "4W", "Four-wheeler invalid carriage (unverified)"),
    VehicleClassGuess("HGV", "OTHER", "Heavy goods vehicle (unverified)"),
    VehicleClassGuess("HMV", "OTHER", "Heavy motor vehicle (unverified)"),
    VehicleClassGuess("HPV", "BUS", "Heavy passenger vehicle / bus (unverified)"),
    VehicleClassGuess("LGV", "4W", "Light goods vehicle (unverified)"),
    VehicleClassGuess("LMV", "4W", "Light motor vehicle (unverified)"),
    VehicleClassGuess("LPV", "4W", "Light passenger vehicle (unverified)"),
    VehicleClassGuess("MGV", "OTHER", "Medium goods vehicle (unverified)"),
    VehicleClassGuess("MMV", "OTHER", "Medium motor vehicle (unverified)"),
    VehicleClassGuess("MPV", "BUS", "Medium passenger vehicle / minibus (unverified)"),
    VehicleClassGuess("OTH", "OTHER", "Other / unclassified VAHAN vehicles (unverified)"),
)


def seed_vehicle_class_map(engine: Engine | None = None) -> int:
    """Idempotently seed all 19 VAHAN state-class codes into core.vehicle_class_map."""
    eng = engine or get_engine()
    sql = text(
        """
        INSERT INTO core.vehicle_class_map (vehicle_class_code, category, description, verified)
        VALUES (:code, :category, :description, false)
        ON CONFLICT (vehicle_class_code) DO UPDATE
        SET category = CASE
                WHEN core.vehicle_class_map.verified THEN core.vehicle_class_map.category
                ELSE EXCLUDED.category
            END,
            description = CASE
                WHEN core.vehicle_class_map.verified THEN core.vehicle_class_map.description
                ELSE EXCLUDED.description
            END;
        """
    )
    with eng.begin() as conn:
        for item in VEHICLE_CLASS_GUESSES:
            conn.execute(
                sql,
                {
                    "code": item.code,
                    "category": item.category,
                    "description": item.description,
                },
            )
    return len(VEHICLE_CLASS_GUESSES)


if __name__ == "__main__":
    count = seed_vehicle_class_map()
    print(f"Seeded {count} rows into core.vehicle_class_map (verified=false).")
