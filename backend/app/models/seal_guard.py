"""Database guard for sealed invoices (PostgreSQL).

The API already refuses to change a sealed invoice. These triggers make the database refuse too, so a bug, a
script or a hand-written query can't change one either:

- a sealed invoice can't be deleted or unsealed;
- of its columns only payment tracking may change (status, amounts paid, reminders, when it was sent), and
  its status can't go back to draft or void;
- its lines can't be added, changed or removed.

Corrections go on a new, linked document: a credit note or a revised copy.
"""

from __future__ import annotations

from sqlalchemy import DDL, event

# Columns that may still change on a sealed invoice: they track payment, not what was invoiced.
MUTABLE = ("status", "paid_total", "sent_at", "reminders_sent", "last_reminder_at", "payment_ref", "recurring_id",
           "updated_at")

_keep = ", ".join(f"'{c}'" for c in MUTABLE)

CREATE_SQL = f"""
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

DROP_SQL = """
DROP TRIGGER IF EXISTS trg_guard_sealed_invoice_line ON invoice_line_items;
DROP TRIGGER IF EXISTS trg_guard_sealed_invoice ON invoices;
DROP FUNCTION IF EXISTS docuflow_guard_sealed_invoice_line();
DROP FUNCTION IF EXISTS docuflow_guard_sealed_invoice();
"""


def _install() -> None:
    """Also create the guard when the schema is built with metadata.create_all (tests, fresh databases)."""
    from app.models.invoicing import InvoiceLineItem

    event.listen(InvoiceLineItem.__table__, "after_create",
                 DDL(CREATE_SQL.replace("%", "%%")).execute_if(dialect="postgresql"))


_install()
