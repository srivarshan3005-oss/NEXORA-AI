"""Semantic memory: embedding column (pgvector `vector` on PostgreSQL, JSON text otherwise) + per-user settings."""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"

def upgrade():
    bind = op.get_bind(); insp = sa.inspect(bind)
    pgv = False
    if bind.dialect.name == "postgresql":
        try:
            with bind.begin_nested(): bind.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector"))
            pgv = True
        except Exception: pgv = False  # no pgvector / no privilege -> JSON fallback column
    cols = {c["name"] for c in insp.get_columns("memory")}
    if "embedding" not in cols:
        if pgv: op.execute("ALTER TABLE memory ADD COLUMN embedding vector")
        else: op.add_column("memory", sa.Column("embedding", sa.Text))
    if "emb_model" not in cols: op.add_column("memory", sa.Column("emb_model", sa.Text))
    if "user_settings" not in insp.get_table_names():
        op.create_table("user_settings", sa.Column("user_id", sa.Integer, primary_key=True),
                        sa.Column("key", sa.Text, primary_key=True), sa.Column("value", sa.Text))

def downgrade():
    raise RuntimeError("Downgrade is intentionally unsupported: it would delete user data.")
