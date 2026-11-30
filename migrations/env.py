"""Alembic environment. Used programmatically (nexora.core.migrate passes a connection) and via the `alembic` CLI."""
from alembic import context
from sqlalchemy import create_engine
from nexora.core import env_cfg as cfg

conn = context.config.attributes.get("connection")
if conn is not None:
    context.configure(connection=conn, target_metadata=None)
    with context.begin_transaction(): context.run_migrations()
else:
    with create_engine(cfg()["db_url"]).connect() as conn:
        context.configure(connection=conn, target_metadata=None)
        with context.begin_transaction(): context.run_migrations()
        conn.commit()
