"""Checkpoints are library-owned; only the initializer creates their tables."""

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg.rows import dict_row
from sqlalchemy.engine import make_url

from hometech.core.config import Settings

CHECKPOINT_TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes")


@contextmanager
def checkpointer(database_url: str) -> Iterator[PostgresSaver]:
    """Own a PostgreSQL saver connection that accepts only the existing plain checkpoint types."""
    url = make_url(database_url)
    with psycopg.connect(
        url.set(drivername="postgresql").render_as_string(hide_password=False),
        autocommit=True,
        prepare_threshold=0,
        row_factory=dict_row,
    ) as connection:
        yield PostgresSaver(connection, serde=JsonPlusSerializer(allowed_msgpack_modules=[]))


def setup(settings: Settings) -> None:
    """Initialize library-owned checkpoint tables using the owner database connection."""
    with checkpointer(settings.admin_database_url) as saver:
        saver.setup()


if __name__ == "__main__":
    setup(Settings())
