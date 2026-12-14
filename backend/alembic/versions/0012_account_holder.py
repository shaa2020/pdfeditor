"""Bank account holder name per business, printed as the payee on invoices.

Revision ID: 0012
Revises: 0011
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0012"
down_revision: Union[str, None] = "0011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("companies", sa.Column("account_holder", sa.String(70), nullable=True))


def downgrade() -> None:
    op.drop_column("companies", "account_holder")
