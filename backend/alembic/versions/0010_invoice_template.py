"""Invoice design: each business picks the look of its invoice PDFs.

Revision ID: 0010
Revises: 0009
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0010"
down_revision: Union[str, None] = "0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("companies", sa.Column("invoice_template", sa.String(20), nullable=False,
                                         server_default="classic"))


def downgrade() -> None:
    op.drop_column("companies", "invoice_template")
