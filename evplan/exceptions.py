"""Typed domain exceptions mapped to API status codes (IMPLEMENTATION_GUIDELINES §4, API_DESIGN.md)."""

from typing import Any


class EvplanError(Exception):
    """Base exception for all evplan domain errors."""

    code: str = "EVPLAN_ERROR"
    http_status: int = 500

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details: dict[str, Any] = details or {}


class ConfigError(EvplanError):
    """Raised when configuration loading or validation fails."""

    code = "CONFIG_ERROR"
    http_status = 500


class DataValidationError(EvplanError):
    """Raised when dataset schema or quality validation fails (API 422)."""

    code = "DATA_VALIDATION_ERROR"
    http_status = 422


class InfeasibleBudgetError(EvplanError):
    """Raised when the provided budget cannot open any feasible increment (API 409)."""

    code = "INFEASIBLE_BUDGET"
    http_status = 409


class SolverError(EvplanError):
    """Raised when an optimisation solver encounters an unrecoverable error (API 500)."""

    code = "SOLVER_ERROR"
    http_status = 500


class InvariantViolation(EvplanError):
    """Raised when mandatory invariants I1-I10 (METHODOLOGY §14) are violated."""

    code = "INVARIANT_VIOLATION"
    http_status = 500
