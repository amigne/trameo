"""Alembic environment. The connection is given by `trameo.db.migrate`."""

from alembic import context
from sqlalchemy import Connection, create_engine

from trameo.db.migrate import include_object
from trameo.db.models import Base

target_metadata = Base.metadata


def run(connection: Connection) -> None:
    context.configure(
        connection=connection, target_metadata=target_metadata, include_object=include_object
    )
    with context.begin_transaction():
        context.run_migrations()


config = context.config
existing = config.attributes.get("connection")
if existing is not None:
    run(existing)
else:
    # Direct use of Alembic (e.g. `alembic revision --autogenerate`).
    engine = create_engine(config.get_main_option("sqlalchemy.url") or "")
    with engine.connect() as conn:
        run(conn)
        conn.commit()
    engine.dispose()
