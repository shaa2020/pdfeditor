"""Calculation record on versions and per-company line-item column names.

Revision ID: 0004
Revises: 0003
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '0004'
down_revision: Union[str, None] = '0003'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column('document_versions', sa.Column('calculation', JSON, nullable=True))
    op.add_column('companies', sa.Column('table_columns', JSON, nullable=True))


def downgrade() -> None:
    op.drop_column('companies', 'table_columns')
    op.drop_column('document_versions', 'calculation')
