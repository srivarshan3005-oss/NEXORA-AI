"""Durable orchestration job state and structured agent events."""
import sqlalchemy as sa
from alembic import op
revision = "0003"
down_revision = "0002"
def upgrade():
    op.create_table("agent_jobs",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer, nullable=False, index=True),
        sa.Column("conversation_id", sa.Integer, nullable=True),
        sa.Column("task", sa.Text, nullable=False),
        sa.Column("provider", sa.Text, nullable=True),
        sa.Column("status", sa.Text, nullable=False, server_default="queued"),
        sa.Column("progress", sa.Integer, nullable=False, server_default="0"),
        sa.Column("current_agent", sa.Text, nullable=True),
        sa.Column("plan", sa.Text, nullable=False, server_default="[]"),
        sa.Column("messages", sa.Text, nullable=False, server_default="[]"),
        sa.Column("result", sa.Text, nullable=True),
        sa.Column("error", sa.Text, nullable=True),
        sa.Column("attempt", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created", sa.Text, nullable=False),
        sa.Column("updated", sa.Text, nullable=False),
        sa.Column("started", sa.Text, nullable=True),
        sa.Column("finished", sa.Text, nullable=True))
    op.create_index("ix_agent_jobs_user_status", "agent_jobs", ["user_id", "status"])
    op.create_table("agent_job_events",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("job_id", sa.Integer, sa.ForeignKey("agent_jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer, nullable=False),
        sa.Column("agent_id", sa.Text, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("payload", sa.Text, nullable=False),
        sa.Column("created", sa.Text, nullable=False))
    op.create_index("ix_agent_job_events_job", "agent_job_events", ["job_id", "id"])
def downgrade():
    raise RuntimeError("Agent job history is intentionally retained; create a backup before manual removal.")
