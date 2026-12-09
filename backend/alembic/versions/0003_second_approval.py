"""Second-person approval of financial edits and organisation settings.

Revision ID: 0003
Revises: 0002
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '0003'
down_revision: Union[str, None] = '0002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column('editing_job_items', sa.Column('approval', JSON, nullable=True))
    op.add_column('document_versions', sa.Column('approvals', JSON, nullable=True))
    op.create_table(
        'app_settings',
        sa.Column('key', sa.String(length=80), nullable=False),
        sa.Column('value', JSON, nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_by_id', sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(['updated_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('key'),
    )
    if op.get_bind().dialect.name == "postgresql":
        # like every other table (0002): hide it from Supabase's auto-generated REST API
        op.execute('ALTER TABLE "app_settings" ENABLE ROW LEVEL SECURITY')


def downgrade() -> None:
    op.drop_table('app_settings')
    op.drop_column('document_versions', 'approvals')
    op.drop_column('editing_job_items', 'approval')
