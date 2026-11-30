"""Platform completion: app settings, document studio, coding projects, background tasks, tool registry, session metadata.

Purely additive and idempotent: existing tables only receive new nullable/defaulted columns, no data is altered or dropped.
"""
import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
T = sa.Text


def _pk(): return sa.Column("id", sa.Integer, primary_key=True, autoincrement=True)


def _add_cols(insp, table, cols):
    have = {c["name"] for c in insp.get_columns(table)}
    for col in cols:
        if col.name not in have: op.add_column(table, col)


def _table(insp, name, *cols):
    if name not in insp.get_table_names(): op.create_table(name, *cols)


def _index(name, table, cols):
    insp = sa.inspect(op.get_bind())
    if name not in {i["name"] for i in insp.get_indexes(table)}: op.create_index(name, table, cols)


def upgrade():
    insp = sa.inspect(op.get_bind())
    _table(insp, "app_settings", sa.Column("key", T, primary_key=True), sa.Column("value", T),
           sa.Column("secret", sa.Integer, server_default="0"), sa.Column("updated", T))
    _add_cols(insp, "agent_jobs", [sa.Column("roles", T)])
    _add_cols(insp, "conversations", [sa.Column("project_id", sa.Integer), sa.Column("model", T)])
    _add_cols(insp, "messages", [sa.Column("attachments", T)])
    _add_cols(insp, "sessions", [sa.Column("created", T), sa.Column("last_used", T), sa.Column("ua", T), sa.Column("ip", T)])
    _add_cols(insp, "memory", [sa.Column("kind", T, server_default="general"), sa.Column("project_id", sa.Integer)])
    _add_cols(insp, "documents", [sa.Column("kind", T), sa.Column("bytes", sa.Integer), sa.Column("sha256", T), sa.Column("page_count", sa.Integer),
                                  sa.Column("extract_status", T), sa.Column("extract_note", T), sa.Column("tables_json", T), sa.Column("meta", T),
                                  sa.Column("embed_status", T)])
    insp = sa.inspect(op.get_bind())
    _table(insp, "doc_pages", _pk(), sa.Column("document_id", sa.Integer, nullable=False), sa.Column("user_id", sa.Integer, nullable=False),
           sa.Column("page", sa.Integer, nullable=False), sa.Column("text", T))
    _table(insp, "doc_chunks", _pk(), sa.Column("document_id", sa.Integer, nullable=False), sa.Column("user_id", sa.Integer, nullable=False),
           sa.Column("page", sa.Integer), sa.Column("idx", sa.Integer), sa.Column("text", T), sa.Column("embedding", T), sa.Column("emb_model", T))
    _table(insp, "doc_analyses", _pk(), sa.Column("user_id", sa.Integer, nullable=False), sa.Column("kind", T, nullable=False),
           sa.Column("document_ids", T), sa.Column("prompt", T), sa.Column("result", T), sa.Column("provider", T), sa.Column("model", T), sa.Column("created", T))
    _table(insp, "projects", _pk(), sa.Column("user_id", sa.Integer, nullable=False), sa.Column("name", T, nullable=False),
           sa.Column("description", T), sa.Column("kind", T, server_default="code"), sa.Column("created", T), sa.Column("updated", T))
    _table(insp, "project_changes", _pk(), sa.Column("project_id", sa.Integer, nullable=False), sa.Column("user_id", sa.Integer, nullable=False),
           sa.Column("path", T), sa.Column("action", T), sa.Column("diff", T), sa.Column("size_before", sa.Integer), sa.Column("size_after", sa.Integer),
           sa.Column("source", T), sa.Column("before_text", T), sa.Column("created", T))
    _table(insp, "project_runs", _pk(), sa.Column("project_id", sa.Integer, nullable=False), sa.Column("user_id", sa.Integer, nullable=False),
           sa.Column("kind", T), sa.Column("language", T), sa.Column("file", T), sa.Column("status", T), sa.Column("exit_code", sa.Integer),
           sa.Column("stdout", T), sa.Column("stderr", T), sa.Column("duration_ms", sa.Integer), sa.Column("created", T))
    _table(insp, "bg_tasks", _pk(), sa.Column("user_id", sa.Integer, nullable=False), sa.Column("kind", T, nullable=False), sa.Column("title", T),
           sa.Column("params", T, server_default="{}"), sa.Column("status", T, nullable=False, server_default="queued"),
           sa.Column("progress", sa.Integer, server_default="0"), sa.Column("attempt", sa.Integer, server_default="0"),
           sa.Column("max_attempts", sa.Integer, server_default="3"), sa.Column("dedupe_key", T), sa.Column("lease_owner", T),
           sa.Column("lease_expires", sa.Float), sa.Column("interval_s", sa.Integer), sa.Column("next_run", sa.Float),
           sa.Column("result", T), sa.Column("error", T), sa.Column("created", T), sa.Column("updated", T),
           sa.Column("started", T), sa.Column("finished", T))
    _table(insp, "bg_task_logs", _pk(), sa.Column("task_id", sa.Integer, nullable=False), sa.Column("user_id", sa.Integer, nullable=False),
           sa.Column("level", T), sa.Column("message", T), sa.Column("created", T))
    _table(insp, "tool_permissions", sa.Column("user_id", sa.Integer, primary_key=True), sa.Column("tool", T, primary_key=True),
           sa.Column("enabled", sa.Integer, server_default="1"))
    _table(insp, "tool_audit", _pk(), sa.Column("user_id", sa.Integer), sa.Column("tool", T), sa.Column("status", T),
           sa.Column("duration_ms", sa.Integer), sa.Column("input_summary", T), sa.Column("error", T), sa.Column("created", T))
    for name, table, cols in [("ix_doc_pages_doc", "doc_pages", ["document_id"]), ("ix_doc_chunks_doc", "doc_chunks", ["document_id"]),
                              ("ix_doc_chunks_user", "doc_chunks", ["user_id"]), ("ix_doc_analyses_user", "doc_analyses", ["user_id"]),
                              ("ix_projects_user", "projects", ["user_id"]), ("ix_project_changes_proj", "project_changes", ["project_id"]), ("ix_project_runs_proj", "project_runs", ["project_id"]),
                              ("ix_bg_tasks_user", "bg_tasks", ["user_id", "status"]), ("ix_bg_task_logs_task", "bg_task_logs", ["task_id"]),
                              ("ix_tool_audit_user", "tool_audit", ["user_id"])]:
        _index(name, table, cols)


def downgrade():
    raise RuntimeError("Downgrade is intentionally unsupported: it would delete user data. Restore a backup instead.")
