"""Typed exceptions and structlog configuration tests (P00)."""

from __future__ import annotations

from evplan.exceptions import (
    ConfigError,
    DataValidationError,
    InfeasibleBudgetError,
    InvariantViolation,
    SolverError,
)
from evplan.logging import configure_logging, get_logger


def test_exception_http_codes() -> None:
    assert DataValidationError("bad schema").http_status == 422
    assert InfeasibleBudgetError("too small").http_status == 409
    assert SolverError("failed").http_status == 500
    assert ConfigError("missing").http_status == 500
    assert InvariantViolation("broken").http_status == 500


def test_structlog_configure_and_bind() -> None:
    configure_logging()
    log = get_logger("evplan.test", run_id="abc123", stage="P00")
    log.info("scaffold_smoke", ok=True)
