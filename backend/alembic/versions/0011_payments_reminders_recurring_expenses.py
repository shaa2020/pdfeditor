"""Online payments, payment reminders, recurring invoices and expenses (receipts).

Revision ID: 0011
Revises: 0010
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0011"
down_revision: Union[str, None] = "0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tenant_column() -> sa.Column:
    return sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
                     nullable=False, index=True)


def upgrade() -> None:
    op.add_column("companies", sa.Column("mollie_key_enc", sa.Text()))
    op.add_column("companies", sa.Column("reminders_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("companies", sa.Column("reminder_days", sa.String(40), nullable=False, server_default="7,14,30"))

    op.create_table(
        "recurring_invoices",
        sa.Column("id", sa.Uuid(), primary_key=True), _tenant_column(),
        sa.Column("company_id", sa.Uuid(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False,
                  index=True),
        sa.Column("source_invoice_id", sa.Uuid(), sa.ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False,
                  index=True),
        sa.Column("interval_months", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("next_date", sa.Date(), nullable=False, index=True),
        sa.Column("end_date", sa.Date()),
        sa.Column("auto_issue", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("auto_send", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_invoice_id", sa.Uuid(), sa.ForeignKey("invoices.id", ondelete="SET NULL")),
        sa.Column("last_error", sa.Text()),
        sa.Column("created_by_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.add_column("invoices", sa.Column("pay_token", sa.String(48)))
    op.add_column("invoices", sa.Column("payment_ref", sa.String(64)))
    # Every invoice gets its unguessable pay-link token (random UUID bytes from the database's CSPRNG).
    op.execute(sa.text("UPDATE invoices SET pay_token = replace(gen_random_uuid()::text, '-', '') "
                       "|| substr(replace(gen_random_uuid()::text, '-', ''), 1, 16)"))
    op.create_index("ix_invoices_pay_token", "invoices", ["pay_token"], unique=True)
    op.add_column("invoices", sa.Column("reminders_sent", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("invoices", sa.Column("last_reminder_at", sa.DateTime(timezone=True)))
    op.add_column("invoices", sa.Column("recurring_id", sa.Uuid(),
                                        sa.ForeignKey("recurring_invoices.id", ondelete="SET NULL", name="fk_invoices_recurring_id")))
    op.create_index("ix_invoices_recurring_id", "invoices", ["recurring_id"])

    op.create_table(
        "expenses",
        sa.Column("id", sa.Uuid(), primary_key=True), _tenant_column(),
        sa.Column("company_id", sa.Uuid(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False,
                  index=True),
        sa.Column("supplier", sa.String(255), nullable=False, server_default=""),
        sa.Column("expense_date", sa.Date(), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("category", sa.String(40), nullable=False, server_default="other"),
        sa.Column("currency", sa.String(3), nullable=False, server_default="EUR"),
        sa.Column("total", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("vat_amount", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("vat_rate", sa.Numeric(7, 4)),
        sa.Column("status", sa.String(20), nullable=False, server_default="confirmed"),
        sa.Column("file_key", sa.String(512)), sa.Column("file_name", sa.String(255)),
        sa.Column("file_type", sa.String(80)), sa.Column("read_text", sa.Text()),
        sa.Column("created_by_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_expenses_company_date", "expenses", ["company_id", "expense_date"])

    for table in ("recurring_invoices", "expenses"):
        op.execute(sa.text(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY'))


def downgrade() -> None:
    for table in ("expenses", "recurring_invoices"):
        op.execute(sa.text(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY'))
    op.drop_table("expenses")
    op.drop_index("ix_invoices_recurring_id", "invoices")
    op.drop_column("invoices", "recurring_id")
    op.drop_column("invoices", "last_reminder_at")
    op.drop_column("invoices", "reminders_sent")
    op.drop_index("ix_invoices_pay_token", "invoices")
    op.drop_column("invoices", "pay_token")
    op.drop_column("invoices", "payment_ref")
    op.drop_table("recurring_invoices")
    op.drop_column("companies", "reminder_days")
    op.drop_column("companies", "reminders_enabled")
    op.drop_column("companies", "mollie_key_enc")
