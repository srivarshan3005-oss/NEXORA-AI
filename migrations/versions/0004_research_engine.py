"""Persistent evidence-first research projects, sources and events."""
import sqlalchemy as sa
from alembic import op
revision = "0004"
down_revision = "0003"
def upgrade():
    op.create_table('research_projects',
        sa.Column('id',sa.Integer,primary_key=True,autoincrement=True),sa.Column('user_id',sa.Integer,nullable=False,index=True),
        sa.Column('question',sa.Text,nullable=False),sa.Column('status',sa.Text,nullable=False,server_default='created'),
        sa.Column('provider',sa.Text,nullable=False,server_default='duckduckgo-html'),sa.Column('plan',sa.Text,nullable=False,server_default='{}'),
        sa.Column('report',sa.Text,nullable=True),sa.Column('error',sa.Text,nullable=True),sa.Column('created',sa.Text,nullable=False),sa.Column('updated',sa.Text,nullable=False))
    op.create_index('ix_research_user_created','research_projects',['user_id','created'])
    op.create_table('research_sources',
        sa.Column('id',sa.Integer,primary_key=True,autoincrement=True),sa.Column('project_id',sa.Integer,sa.ForeignKey('research_projects.id',ondelete='CASCADE'),nullable=False),
        sa.Column('user_id',sa.Integer,nullable=False),sa.Column('title',sa.Text,nullable=False),sa.Column('url',sa.Text,nullable=False),sa.Column('provider',sa.Text,nullable=False),
        sa.Column('published',sa.Text,nullable=True),sa.Column('snippet',sa.Text,nullable=True),sa.Column('text',sa.Text,nullable=True),sa.Column('content_hash',sa.Text,nullable=True),
        sa.Column('retrieved_at',sa.Text,nullable=False),sa.Column('error',sa.Text,nullable=True))
    op.create_index('ix_research_sources_project','research_sources',['project_id','id'])
    op.create_table('research_events',sa.Column('id',sa.Integer,primary_key=True,autoincrement=True),sa.Column('project_id',sa.Integer,sa.ForeignKey('research_projects.id',ondelete='CASCADE'),nullable=False),sa.Column('user_id',sa.Integer,nullable=False),sa.Column('kind',sa.Text,nullable=False),sa.Column('payload',sa.Text,nullable=False),sa.Column('created',sa.Text,nullable=False))
    op.create_index('ix_research_events_project','research_events',['project_id','id'])
def downgrade():
    raise RuntimeError('Research history is intentionally retained; back up before manual removal.')
