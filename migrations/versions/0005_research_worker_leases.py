"""Add durable cancellation and expiring worker leases for research jobs."""
import sqlalchemy as sa
from alembic import op
revision = '0005'
down_revision = '0004'
def upgrade():
    op.add_column('research_projects', sa.Column('cancel_requested', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('research_projects', sa.Column('lease_owner', sa.Text(), nullable=True))
    op.add_column('research_projects', sa.Column('lease_until', sa.Text(), nullable=True))
    # A user cannot accidentally launch identical active work twice. Completed work
    # remains repeatable and historical records are preserved.
    op.create_index('uq_research_active_dedupe','research_projects',['user_id','provider','question'],unique=True,
                    sqlite_where=sa.text("status IN ('queued','running')"),
                    postgresql_where=sa.text("status IN ('queued','running')"))
def downgrade():
    op.drop_index('uq_research_active_dedupe',table_name='research_projects')
    op.drop_column('research_projects','lease_until')
    op.drop_column('research_projects','lease_owner')
    op.drop_column('research_projects','cancel_requested')
