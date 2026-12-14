from alembic import context

from hometech.core.config import Settings
from hometech.db import models  # noqa: F401
from hometech.db.session import Base, create_database_engine


def run_migrations():
    if context.is_offline_mode():
        context.configure(
            url=Settings().admin_database_url,
            target_metadata=Base.metadata,
            literal_binds=True,
            dialect_opts={"paramstyle": "named"},
        )
        with context.begin_transaction():
            context.run_migrations()
    else:
        settings = Settings()
        engine = create_database_engine(
            settings.model_copy(update={"database_url": settings.admin_database_url})
        )
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=Base.metadata)
            with context.begin_transaction():
                context.run_migrations()
        engine.dispose()


run_migrations()
