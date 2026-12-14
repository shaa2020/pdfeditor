"""Payment QR code on invoices: per business on/off switch and an optional BIC.

Revision ID: 0009
Revises: 0008
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0009"
down_revision: Union[str, None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("companies", sa.Column("bic", sa.String(11), nullable=True))
    op.add_column("companies", sa.Column("payment_qr", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    op.drop_column("companies", "payment_qr")
    op.drop_column("companies", "bic")
