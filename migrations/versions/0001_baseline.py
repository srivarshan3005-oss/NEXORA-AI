"""Baseline schema (v0.1/v0.2). Idempotent: adopts existing SQLite databases without touching their data."""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
T = sa.Text
def _pk(): return sa.Column("id", sa.Integer, primary_key=True, autoincrement=True)
def _uid(): return sa.Column("user_id", sa.Integer, server_default="0")

def spec():
    return {
        "conversations": [_pk(), sa.Column("title", T), sa.Column("created", T), _uid(),
                          sa.Column("pinned", sa.Integer, server_default="0"), sa.Column("archived", sa.Integer, server_default="0")],
        "messages": [_pk(), sa.Column("conv_id", sa.Integer, sa.ForeignKey("conversations.id", ondelete="CASCADE")),
                     sa.Column("role", T), sa.Column("content", T), sa.Column("provider", T), sa.Column("model", T), sa.Column("created", T)],
        "tasks": [_pk(), sa.Column("conv_id", sa.Integer), sa.Column("intent", T), sa.Column("plan", T), sa.Column("status", T),
                  sa.Column("result", T), sa.Column("created", T), _uid()],
        "usage": [_pk(), sa.Column("provider", T), sa.Column("model", T), sa.Column("prompt_tokens", sa.Integer),
                  sa.Column("completion_tokens", sa.Integer), sa.Column("created", T), _uid()],
        "notes": [_pk(), sa.Column("body", T), sa.Column("created", T), _uid()],
        "users": [_pk(), sa.Column("username", T, unique=True, nullable=False), sa.Column("pw_hash", T), sa.Column("role", T), sa.Column("created", T)],
        "sessions": [sa.Column("token_hash", T, primary_key=True), sa.Column("user_id", sa.Integer), sa.Column("expires", sa.Float)],
        "audit": [_pk(), sa.Column("user_id", sa.Integer), sa.Column("action", T), sa.Column("detail", T), sa.Column("created", T)],
        "memory": [_pk(), sa.Column("user_id", sa.Integer), sa.Column("body", T), sa.Column("created", T)],
        "documents": [_pk(), sa.Column("user_id", sa.Integer), sa.Column("name", T), sa.Column("content", T), sa.Column("created", T)],
    }
INDEXES = [("conversations", "user_id"), ("messages", "conv_id"), ("tasks", "user_id"), ("tasks", "conv_id"), ("usage", "user_id"),
           ("notes", "user_id"), ("sessions", "user_id"), ("audit", "user_id"), ("memory", "user_id"), ("documents", "user_id")]

def upgrade():
    insp = sa.inspect(op.get_bind()); have = set(insp.get_table_names())
    for name, cols in spec().items():
        if name not in have: op.create_table(name, *cols)
    for name, cols in spec().items():  # existing tables: add only missing plain columns (never alter or drop data)
        if name in have:
            present = {c["name"] for c in insp.get_columns(name)}
            for col in cols:
                if col.name not in present and not col.foreign_keys: op.add_column(name, col)
    insp = sa.inspect(op.get_bind())
    for t, col in INDEXES:
        if f"ix_{t}_{col}" not in {i["name"] for i in insp.get_indexes(t)}: op.create_index(f"ix_{t}_{col}", t, [col])

def downgrade():
    raise RuntimeError("Baseline downgrade is intentionally unsupported: it would delete user data.")
