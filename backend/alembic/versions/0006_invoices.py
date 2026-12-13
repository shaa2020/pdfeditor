"""Add customer, product, invoice, and manual payment records.

Revision ID: 0006
Revises: 0005
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0006"
down_revision: Union[str, None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tenant_column() -> sa.Column:
    return sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
                     nullable=False, index=True)


def upgrade() -> None:
    op.create_table(
        "invoice_customers",
        sa.Column("id", sa.Uuid(), primary_key=True), _tenant_column(),
        sa.Column("company_id", sa.Uuid(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False), sa.Column("legal_name", sa.String(255)),
        sa.Column("email", sa.String(255)), sa.Column("phone", sa.String(50)),
        sa.Column("tax_number", sa.String(50)), sa.Column("address", sa.String(255)),
        sa.Column("postal_code", sa.String(30)), sa.Column("city", sa.String(120)),
        sa.Column("country", sa.String(80)), sa.Column("notes", sa.Text()),
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_invoice_customers_company_id", "invoice_customers", ["company_id"])
    op.create_index("ix_invoice_customers_company_name", "invoice_customers", ["company_id", "name"])

    op.create_table(
        "product_services",
        sa.Column("id", sa.Uuid(), primary_key=True), _tenant_column(),
        sa.Column("company_id", sa.Uuid(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False), sa.Column("description", sa.Text()),
        sa.Column("unit", sa.String(40), nullable=False, server_default="unit"),
        sa.Column("unit_price", sa.Numeric(18, 4), nullable=False),
        sa.Column("tax_rate", sa.Numeric(7, 4), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(3), nullable=False, server_default="EUR"),
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("company_id", "name", name="uq_product_company_name"),
    )
    op.create_index("ix_product_services_company_id", "product_services", ["company_id"])

    op.create_table(
        "invoices",
        sa.Column("id", sa.Uuid(), primary_key=True), _tenant_column(),
        sa.Column("company_id", sa.Uuid(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("customer_id", sa.Uuid(), sa.ForeignKey("invoice_customers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("invoice_number", sa.String(80)), sa.Column("status", sa.String(24), nullable=False),
        sa.Column("invoice_date", sa.Date(), nullable=False), sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("subtotal", sa.Numeric(18, 4), nullable=False), sa.Column("tax_total", sa.Numeric(18, 4), nullable=False),
        sa.Column("total", sa.Numeric(18, 4), nullable=False), sa.Column("paid_total", sa.Numeric(18, 4), nullable=False),
        sa.Column("notes", sa.Text()), sa.Column("terms", sa.Text()),
        sa.Column("seller_snapshot", sa.JSON()), sa.Column("customer_snapshot", sa.JSON()),
        sa.Column("issued_at", sa.DateTime(timezone=True)), sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("created_by_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("company_id", "invoice_number", name="uq_invoice_company_number"),
    )
    op.create_index("ix_invoices_company_id", "invoices", ["company_id"])
    op.create_index("ix_invoices_customer_id", "invoices", ["customer_id"])
    op.create_index("ix_invoices_status", "invoices", ["status"])
    op.create_index("ix_invoices_workspace_status", "invoices", ["workspace_id", "status"])
    op.create_index("ix_invoices_company_due_date", "invoices", ["company_id", "due_date"])

    op.create_table(
        "invoice_line_items",
        sa.Column("id", sa.Uuid(), primary_key=True), _tenant_column(),
        sa.Column("invoice_id", sa.Uuid(), sa.ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_id", sa.Uuid(), sa.ForeignKey("product_services.id", ondelete="SET NULL")),
        sa.Column("position", sa.Integer(), nullable=False), sa.Column("description", sa.Text(), nullable=False),
        sa.Column("quantity", sa.Numeric(18, 4), nullable=False), sa.Column("unit", sa.String(40), nullable=False),
        sa.Column("unit_price", sa.Numeric(18, 4), nullable=False), sa.Column("tax_rate", sa.Numeric(7, 4), nullable=False),
        sa.Column("line_subtotal", sa.Numeric(18, 4), nullable=False),
        sa.Column("line_tax", sa.Numeric(18, 4), nullable=False), sa.Column("line_total", sa.Numeric(18, 4), nullable=False),
        sa.UniqueConstraint("invoice_id", "position", name="uq_invoice_line_position"),
    )
    op.create_index("ix_invoice_line_items_invoice_id", "invoice_line_items", ["invoice_id"])

    op.create_table(
        "invoice_payments",
        sa.Column("id", sa.Uuid(), primary_key=True), _tenant_column(),
        sa.Column("invoice_id", sa.Uuid(), sa.ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("method", sa.String(30), nullable=False, server_default="bank_transfer"),
        sa.Column("reference", sa.String(160)), sa.Column("note", sa.Text()),
        sa.Column("created_by_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_invoice_payments_invoice_id", "invoice_payments", ["invoice_id"])
    op.create_index("ix_invoice_payments_invoice_paid_at", "invoice_payments", ["invoice_id", "paid_at"])

    for table in ("invoice_customers", "product_services", "invoices", "invoice_line_items", "invoice_payments"):
        op.execute(sa.text(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY'))


def downgrade() -> None:
    for table in ("invoice_payments", "invoice_line_items", "invoices", "product_services", "invoice_customers"):
        op.execute(sa.text(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY'))
    op.drop_table("invoice_payments")
    op.drop_table("invoice_line_items")
    op.drop_table("invoices")
    op.drop_table("product_services")
    op.drop_table("invoice_customers")
