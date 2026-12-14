"""Shared SQLAlchemy metadata and connection/session factory construction."""

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from hometech.core.config import Settings
from hometech.core.limits import HEALTH_TIMEOUT_SECONDS


class Base(DeclarativeBase):
    """Own application metadata; checkpoint tables remain library-managed."""

    pass


def create_database_engine(settings: Settings) -> Engine:
    """Construct a pooled engine with bounded connect time and stale-connection checks."""
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": HEALTH_TIMEOUT_SECONDS},
    )


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Keep loaded records usable after commits for service and worker operations."""
    return sessionmaker(bind=engine, expire_on_commit=False)
