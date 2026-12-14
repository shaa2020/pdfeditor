"""Dutch invoicing: invoice types, VAT treatments, discounts and business legal details.

Revision ID: 0008
Revises: 0007
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0008"
down_revision: Union[str, None] = "0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INVOICE_COLUMNS = [
    ("discount_total", sa.Numeric(18, 4), dict(nullable=False, server_default="0")),
    ("document_kind", sa.String(20), dict(nullable=False, server_default="invoice")),
    ("invoice_type", sa.String(40), dict(nullable=False, server_default="sales")),
    ("vat_treatment", sa.String(40), dict(nullable=False, server_default="standard")),
    ("vat_basis", sa.String(40), {}),
    ("vat_note", sa.Text(), {}),
    ("vat_breakdown", sa.JSON(), {}),
    ("language", sa.String(5), dict(nullable=False, server_default="nl")),
    ("supply_date", sa.Date(), {}),
    ("period_start", sa.Date(), {}),
    ("period_end", sa.Date(), {}),
    ("reference", sa.String(200), {}),
    ("payment_method", sa.String(30), {}),
    ("eur_rate", sa.Numeric(18, 8), {}),
]


def upgrade() -> None:
    for name, type_, kw in INVOICE_COLUMNS:
        op.add_column("invoices", sa.Column(name, type_, **kw))
    op.add_column("invoices", sa.Column("related_invoice_id", sa.Uuid(),
                                        sa.ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=True))
    op.create_index("ix_invoices_related_invoice_id", "invoices", ["related_invoice_id"])
    op.create_index("ix_invoices_document_kind", "invoices", ["document_kind"])
    op.create_index("ix_invoices_invoice_type", "invoices", ["invoice_type"])

    op.add_column("invoice_line_items", sa.Column("vat_code", sa.String(40), nullable=False, server_default="21"))
    op.add_column("invoice_line_items", sa.Column("discount_percent", sa.Numeric(7, 4), nullable=False,
                                                  server_default="0"))
    op.add_column("invoice_line_items", sa.Column("line_discount", sa.Numeric(18, 4), nullable=False,
                                                  server_default="0"))
    op.add_column("invoice_line_items", sa.Column("supply_date", sa.Date()))
    # Existing lines keep their rate: 21, 9 and 0 map to those codes, anything else stays as a custom rate.
    op.execute("UPDATE invoice_line_items SET vat_code = CASE "
               "WHEN tax_rate = 21 THEN '21' WHEN tax_rate = 9 THEN '9' WHEN tax_rate = 0 THEN '0' "
               "ELSE 'custom' END")

    op.add_column("invoice_customers", sa.Column("is_business", sa.Boolean(), nullable=False,
                                                 server_default=sa.true()))
    op.add_column("companies", sa.Column("legal_form", sa.String(30)))
    op.add_column("companies", sa.Column("rsin", sa.String(20)))
    op.add_column("companies", sa.Column("kor_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("companies", sa.Column("invoice_language", sa.String(5), nullable=False, server_default="nl"))


def downgrade() -> None:
    for column in ("invoice_language", "kor_enabled", "rsin", "legal_form"):
        op.drop_column("companies", column)
    op.drop_column("invoice_customers", "is_business")
    for column in ("supply_date", "line_discount", "discount_percent", "vat_code"):
        op.drop_column("invoice_line_items", column)
    op.drop_index("ix_invoices_invoice_type", table_name="invoices")
    op.drop_index("ix_invoices_document_kind", table_name="invoices")
    op.drop_index("ix_invoices_related_invoice_id", table_name="invoices")
    op.drop_column("invoices", "related_invoice_id")
    for name, _, _ in reversed(INVOICE_COLUMNS):
        op.drop_column("invoices", name)
