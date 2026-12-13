"""National-to-state alpha-fair allocation and full hierarchical planner (METHODOLOGY §6.3, §6.4)."""

from evplan.alloc_state.allocator import split_national
from evplan.alloc_state.pipeline import (
    NationalPlanResult,
    PreparedNationalContext,
    plan,
    prepare_national_context,
    replay_city_trace,
    solve_from_prepared,
    verify_plan_invariants,
)

__all__ = [
    "NationalPlanResult",
    "PreparedNationalContext",
    "plan",
    "prepare_national_context",
    "replay_city_trace",
    "solve_from_prepared",
    "split_national",
    "verify_plan_invariants",
]
