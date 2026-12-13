"""evplan: Budget-driven hierarchical EV charging infrastructure planner for India."""

from evplan.exceptions import (
    ConfigError,
    DataValidationError,
    EvplanError,
    InfeasibleBudgetError,
    InvariantViolation,
    SolverError,
)

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "EvplanError",
    "ConfigError",
    "DataValidationError",
    "InfeasibleBudgetError",
    "SolverError",
    "InvariantViolation",
]
