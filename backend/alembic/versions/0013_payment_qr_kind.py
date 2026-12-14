"""Which payment QR code invoices carry: a link to the pay page (any phone camera) or the bank-app code.

Revision ID: 0013
Revises: 0012
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0013"
down_revision: Union[str, None] = "0012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("companies", sa.Column("payment_qr_kind", sa.String(10), nullable=False, server_default="link"))


def downgrade() -> None:
    op.drop_column("companies", "payment_qr_kind")
