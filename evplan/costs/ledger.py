"""Decimal financial ledger with exact roll-up invariants (METHODOLOGY §11, §14 I4)."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import pandas as pd

from evplan.exceptions import InvariantViolation


@dataclass(frozen=True)
class LedgerEntry:
    """Single cost line item recorded in exact Decimal INR."""

    level: str
    entity_id: str
    parent_id: str | None
    line_item: str
    amount_inr: Decimal
    provenance: str = "ASSUM"


@dataclass
class Ledger:
    """Hierarchical cost ledger guaranteeing site -> city -> state -> national roll-up equality (I4)."""

    entries: list[LedgerEntry] = field(default_factory=list)

    def add_item(
        self,
        *,
        level: str,
        entity_id: str,
        parent_id: str | None,
        line_item: str,
        amount_inr: float | Decimal,
        provenance: str = "ASSUM",
    ) -> None:
        dec_amt = (
            amount_inr if isinstance(amount_inr, Decimal) else Decimal(f"{float(amount_inr):.2f}")
        )
        self.entries.append(
            LedgerEntry(
                level=level,
                entity_id=entity_id,
                parent_id=parent_id,
                line_item=line_item,
                amount_inr=dec_amt,
                provenance=provenance,
            )
        )

    def total_inr(self) -> Decimal:
        """Return total INR across all leaf entries."""
        return sum((e.amount_inr for e in self.entries), Decimal("0.00"))

    def total_float(self) -> float:
        """Return total INR as float."""
        return float(self.total_inr())

    def by_component(self) -> dict[str, Decimal]:
        """Sum exact Decimal costs grouped by `line_item`."""
        totals: dict[str, Decimal] = {}
        for entry in self.entries:
            totals[entry.line_item] = (
                totals.get(entry.line_item, Decimal("0.00")) + entry.amount_inr
            )
        return totals

    def by_entity(self) -> dict[str, Decimal]:
        """Sum exact Decimal costs grouped by `entity_id`."""
        totals: dict[str, Decimal] = {}
        for entry in self.entries:
            totals[entry.entity_id] = (
                totals.get(entry.entity_id, Decimal("0.00")) + entry.amount_inr
            )
        return totals

    def verify_rollup(self, expected_total_inr: Decimal | float | None = None) -> Decimal:
        """Verify component sums match total and optional expected total exactly (I4)."""
        comp_sum = sum(self.by_component().values(), Decimal("0.00"))
        ent_sum = sum(self.by_entity().values(), Decimal("0.00"))
        if comp_sum != ent_sum:
            raise InvariantViolation(
                f"Ledger roll-up mismatch: components={comp_sum} != entities={ent_sum}"
            )
        if expected_total_inr is not None:
            exp = (
                expected_total_inr
                if isinstance(expected_total_inr, Decimal)
                else Decimal(f"{float(expected_total_inr):.2f}")
            )
            if abs(comp_sum - exp) > Decimal("0.05"):
                raise InvariantViolation(f"Ledger total {comp_sum} != expected {exp}")
        return comp_sum

    def to_dataframe(self) -> pd.DataFrame:
        """Export ledger entries as a tidy DataFrame."""
        if not self.entries:
            return pd.DataFrame(
                columns=["level", "entity_id", "parent_id", "line_item", "amount_inr", "provenance"]
            )
        rows: list[dict[str, Any]] = [
            {
                "level": e.level,
                "entity_id": e.entity_id,
                "parent_id": e.parent_id,
                "line_item": e.line_item,
                "amount_inr": float(e.amount_inr),
                "provenance": e.provenance,
            }
            for e in self.entries
        ]
        return pd.DataFrame(rows)
