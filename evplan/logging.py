"""Structured JSON logging via structlog (IMPLEMENTATION_GUIDELINES §4)."""

from __future__ import annotations

import logging
from typing import Any

import structlog


def configure_logging(level: int = logging.INFO) -> None:
    """Configure structlog to emit structured JSON log records."""
    logging.basicConfig(format="%(message)s", level=level)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str = "evplan", **bound_context: Any) -> structlog.stdlib.BoundLogger:
    """Return a structured logger with optional bound context fields (e.g., run_id, stage)."""
    logger: structlog.stdlib.BoundLogger = structlog.get_logger(name)
    if bound_context:
        logger = logger.bind(**bound_context)
    return logger
