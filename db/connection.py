"""SQLAlchemy engine and session helpers reading DATABASE_URL from environment."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

_REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_env_if_needed() -> None:
    env_path = _REPO_ROOT / ".env"
    if env_path.exists():
        load_dotenv(env_path, override=False)


def get_database_url() -> str:
    """Return DATABASE_URL from environment (loading .env if present)."""
    _load_env_if_needed()
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        user = os.environ.get("POSTGRES_USER", "urjax")
        password = os.environ.get("POSTGRES_PASSWORD", "urjax_dev_change_me")
        host = os.environ.get("POSTGRES_HOST", "localhost")
        port = os.environ.get("POSTGRES_PORT", "5432")
        db_name = os.environ.get("POSTGRES_DB", "urjax")
        url = f"postgresql+psycopg://{user}:{password}@{host}:{port}/{db_name}"
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


@lru_cache(maxsize=4)
def get_engine(database_url: str | None = None, *, echo: bool = False) -> Engine:
    """Return a cached SQLAlchemy Engine configured for PostgreSQL 16 + PostGIS."""
    url = database_url or get_database_url()
    return create_engine(url, pool_pre_ping=True, future=True, echo=echo)


def get_session_factory(database_url: str | None = None) -> sessionmaker[Session]:
    """Return a SQLAlchemy sessionmaker bound to the configured engine."""
    return sessionmaker(
        bind=get_engine(database_url), autoflush=False, autocommit=False, future=True
    )


def ping_db(database_url: str | None = None) -> str:
    """Verify database connectivity and return the PostGIS version string."""
    engine = get_engine(database_url)
    with engine.connect() as conn:
        result = conn.execute(text("SELECT PostGIS_Version()")).scalar_one()
    return str(result)
