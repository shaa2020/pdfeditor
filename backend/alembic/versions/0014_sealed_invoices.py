"""Sealed invoices: signed final PDF, its SHA-256 hash, signing keys, and a database guard.

Revision ID: 0014
Revises: 0013
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0014"
down_revision: Union[str, None] = "0013"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Kept here (not imported from the app) so this migration keeps doing what it did when it was written.
MUTABLE = ("status", "paid_total", "sent_at", "reminders_sent", "last_reminder_at", "payment_ref", "recurring_id",
           "updated_at")
_keep = ", ".join(f"'{c}'" for c in MUTABLE)
GUARD = f"""
CREATE OR REPLACE FUNCTION docuflow_guard_sealed_invoice() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.sealed_at IS NOT NULL THEN
      RAISE EXCEPTION 'DocuFlow: sealed invoice % cannot be deleted', OLD.invoice_number USING ERRCODE = 'P0001';
    END IF;
    RETURN OLD;
  END IF;
  IF OLD.sealed_at IS NOT NULL THEN
    IF (to_jsonb(NEW) - ARRAY[{_keep}]) IS DISTINCT FROM (to_jsonb(OLD) - ARRAY[{_keep}])
       OR NEW.status IN ('draft', 'void') THEN
      RAISE EXCEPTION 'DocuFlow: sealed invoice % cannot be changed', OLD.invoice_number USING ERRCODE = 'P0001';
    END IF;
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION docuflow_guard_sealed_invoice_line() RETURNS trigger AS $$
DECLARE
  target uuid;
BEGIN
  IF TG_OP = 'INSERT' THEN target := NEW.invoice_id; ELSE target := OLD.invoice_id; END IF;
  IF EXISTS (SELECT 1 FROM invoices WHERE id = target AND sealed_at IS NOT NULL)
     OR (TG_OP = 'UPDATE' AND EXISTS (SELECT 1 FROM invoices WHERE id = NEW.invoice_id AND sealed_at IS NOT NULL)) THEN
    RAISE EXCEPTION 'DocuFlow: the lines of a sealed invoice cannot be changed' USING ERRCODE = 'P0001';
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_guard_sealed_invoice ON invoices;
CREATE TRIGGER trg_guard_sealed_invoice BEFORE UPDATE OR DELETE ON invoices
  FOR EACH ROW EXECUTE FUNCTION docuflow_guard_sealed_invoice();

DROP TRIGGER IF EXISTS trg_guard_sealed_invoice_line ON invoice_line_items;
CREATE TRIGGER trg_guard_sealed_invoice_line BEFORE INSERT OR UPDATE OR DELETE ON invoice_line_items
  FOR EACH ROW EXECUTE FUNCTION docuflow_guard_sealed_invoice_line();
"""
UNGUARD = """
DROP TRIGGER IF EXISTS trg_guard_sealed_invoice_line ON invoice_line_items;
DROP TRIGGER IF EXISTS trg_guard_sealed_invoice ON invoices;
DROP FUNCTION IF EXISTS docuflow_guard_sealed_invoice_line();
DROP FUNCTION IF EXISTS docuflow_guard_sealed_invoice();
"""


def upgrade() -> None:
    op.add_column("invoices", sa.Column("sealed_at", sa.DateTime(timezone=True)))
    op.add_column("invoices", sa.Column("sealed_by_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")))
    op.add_column("invoices", sa.Column("seal_file_key", sa.String(512)))
    op.add_column("invoices", sa.Column("seal_sha256", sa.String(64)))
    op.add_column("invoices", sa.Column("seal_cert_fingerprint", sa.String(64)))
    op.create_index("ix_invoices_seal_sha256", "invoices", ["seal_sha256"])
    op.create_table(
        "seal_keys",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("company_id", sa.Uuid(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("certificate_pem", sa.Text(), nullable=False),
        sa.Column("private_key_enc", sa.Text(), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False, unique=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_seal_keys_workspace_id", "seal_keys", ["workspace_id"])
    op.create_index("ix_seal_keys_company_id", "seal_keys", ["company_id"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute(sa.text('ALTER TABLE "seal_keys" ENABLE ROW LEVEL SECURITY'))
        op.execute(GUARD)


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(UNGUARD)
        op.execute(sa.text('ALTER TABLE "seal_keys" DISABLE ROW LEVEL SECURITY'))
    op.drop_table("seal_keys")
    op.drop_index("ix_invoices_seal_sha256", "invoices")
    for col in ("seal_cert_fingerprint", "seal_sha256", "seal_file_key", "sealed_by_id", "sealed_at"):
        op.drop_column("invoices", col)
