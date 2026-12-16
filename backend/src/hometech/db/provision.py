"""Provision a local runtime role; only the one-shot initializer uses owner access."""

from typing import cast

from psycopg import Connection, sql
from sqlalchemy.engine import make_url

from hometech.agent.persistence import CHECKPOINT_TABLES
from hometech.core.config import Settings
from hometech.db import models  # noqa: F401  # Register tables in Base.metadata for grants.
from hometech.db.session import Base, create_database_engine


def provision_runtime_role(settings: Settings) -> None:
    """Provision local runtime CRUD grants using owner credentials, always closing the engine."""
    runtime = make_url(settings.database_url)
    owner = make_url(settings.admin_database_url)
    if runtime.username == owner.username:
        raise ValueError("Runtime and migration database users must be different.")
    if not runtime.username or not runtime.password:
        raise ValueError("Configure runtime database credentials before initialization.")
    engine = create_database_engine(
        settings.model_copy(update={"database_url": settings.admin_database_url})
    )
    try:
        with engine.begin() as connection:
            driver = cast(Connection[tuple[object, ...]], connection.connection.driver_connection)
            cursor = driver.cursor()
            try:
                cursor.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (runtime.username,))
                if cursor.fetchone() is None:
                    cursor.execute(
                        sql.SQL("CREATE ROLE {} LOGIN").format(sql.Identifier(runtime.username))
                    )
                cursor.execute(
                    sql.SQL(
                        "ALTER ROLE {} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD {}"
                    ).format(sql.Identifier(runtime.username), sql.Literal(runtime.password))
                )
                cursor.execute(
                    sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(
                        sql.Identifier(runtime.username)
                    )
                )
                for table in [*Base.metadata.tables, *CHECKPOINT_TABLES]:
                    cursor.execute(
                        sql.SQL(
                            "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.{} TO {}"
                        ).format(sql.Identifier(table), sql.Identifier(runtime.username))
                    )
            finally:
                cursor.close()
    finally:
        engine.dispose()


if __name__ == "__main__":
    provision_runtime_role(Settings())
