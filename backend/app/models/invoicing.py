"""Invoice generation models; payment provider integration is intentionally separate."""

from __future__ import annotations

import secrets
import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.models import JSONType, Base, TenantScopedMixin, TimestampMixin, utcnow


class InvoiceCustomer(TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "invoice_customers"
    __table_args__ = (Index("ix_invoice_customers_company_name", "company_id", "name"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    legal_name: Mapped[str | None] = mapped_column(String(255))
    email: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(50))
    tax_number: Mapped[str | None] = mapped_column(String(50))
    address: Mapped[str | None] = mapped_column(String(255))
    postal_code: Mapped[str | None] = mapped_column(String(30))
    city: Mapped[str | None] = mapped_column(String(120))
    country: Mapped[str | None] = mapped_column(String(80))
    # A business customer (B2B) or a consumer; decides reverse charge, OSS and which details are needed.
    is_business: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow,
                                                 nullable=False)


class ProductService(TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "product_services"
    __table_args__ = (UniqueConstraint("company_id", "name", name="uq_product_company_name"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    unit: Mapped[str] = mapped_column(String(40), default="unit", nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(7, 4), default=Decimal("0"), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="EUR", nullable=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow,
                                                 nullable=False)


class Invoice(TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("company_id", "invoice_number", name="uq_invoice_company_number"),
        Index("ix_invoices_workspace_status", "workspace_id", "status"),
        Index("ix_invoices_company_due_date", "company_id", "due_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoice_customers.id", ondelete="RESTRICT"), index=True)
    invoice_number: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(24), default="draft", nullable=False, index=True)
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="EUR", nullable=False)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"), nullable=False)
    tax_total: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"), nullable=False)
    total: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"), nullable=False)
    paid_total: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"), nullable=False)
    discount_total: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"), nullable=False)
    # Dutch invoicing: see app/services/nl_invoicing and docs/dutch-invoicing.md
    document_kind: Mapped[str] = mapped_column(String(20), default="invoice", nullable=False, index=True)
    invoice_type: Mapped[str] = mapped_column(String(40), default="sales", nullable=False, index=True)
    vat_treatment: Mapped[str] = mapped_column(String(40), default="standard", nullable=False)
    vat_basis: Mapped[str | None] = mapped_column(String(40))  # exemption or zero-rate basis key
    vat_note: Mapped[str | None] = mapped_column(Text)  # basis in the user's own words
    vat_breakdown: Mapped[list | None] = mapped_column(JSONType)
    language: Mapped[str] = mapped_column(String(5), default="nl", nullable=False)
    supply_date: Mapped[date | None] = mapped_column(Date)
    period_start: Mapped[date | None] = mapped_column(Date)
    period_end: Mapped[date | None] = mapped_column(Date)
    reference: Mapped[str | None] = mapped_column(String(200))
    payment_method: Mapped[str | None] = mapped_column(String(30))
    eur_rate: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))  # euro value of one unit of the currency
    related_invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("invoices.id", ondelete="RESTRICT"), index=True)
    notes: Mapped[str | None] = mapped_column(Text)
    terms: Mapped[str | None] = mapped_column(Text)
    seller_snapshot: Mapped[dict | None] = mapped_column(JSONType)
    customer_snapshot: Mapped[dict | None] = mapped_column(JSONType)
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Secret part of the customer's online payment link (/api/pay/<token>).
    pay_token: Mapped[str | None] = mapped_column(String(48), unique=True, index=True,
                                                  default=lambda: secrets.token_hex(24))
    payment_ref: Mapped[str | None] = mapped_column(String(64))  # last online payment started (Mollie id)
    reminders_sent: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    last_reminder_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    recurring_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("recurring_invoices.id", ondelete="SET NULL", use_alter=True, name="fk_invoices_recurring_id"), index=True)
    # Sealed: the final PDF was signed and stored, and the invoice can never change again (see invoice_seal.py).
    # The database refuses changes to a sealed invoice too (seal_guard.py).
    sealed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sealed_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    seal_file_key: Mapped[str | None] = mapped_column(String(512))
    seal_sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    seal_cert_fingerprint: Mapped[str | None] = mapped_column(String(64))
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow,
                                                 nullable=False)

    lines: Mapped[list[InvoiceLineItem]] = relationship(back_populates="invoice", cascade="all, delete-orphan",
                                                         order_by="InvoiceLineItem.position")
    payments: Mapped[list[InvoicePayment]] = relationship(back_populates="invoice", cascade="all, delete-orphan",
                                                          order_by="InvoicePayment.paid_at")
    customer: Mapped[InvoiceCustomer] = relationship()


class SealKey(TenantScopedMixin, Base):
    """A business's key for signing sealed invoices: a self-signed certificate and its encrypted private key.

    Old keys are kept (inactive) so invoices sealed with them can still be checked.
    """

    __tablename__ = "seal_keys"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    certificate_pem: Mapped[str] = mapped_column(Text, nullable=False)
    private_key_enc: Mapped[str] = mapped_column(Text, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)  # SHA-256 of the certificate
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class InvoiceLineItem(TenantScopedMixin, Base):
    __tablename__ = "invoice_line_items"
    __table_args__ = (UniqueConstraint("invoice_id", "position", name="uq_invoice_line_position"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("product_services.id", ondelete="SET NULL"))
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(40), default="unit", nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(7, 4), default=Decimal("0"), nullable=False)
    vat_code: Mapped[str] = mapped_column(String(40), default="21", nullable=False)
    discount_percent: Mapped[Decimal] = mapped_column(Numeric(7, 4), default=Decimal("0"), nullable=False)
    line_discount: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"), nullable=False)
    supply_date: Mapped[date | None] = mapped_column(Date)
    line_subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    line_tax: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)

    invoice: Mapped[Invoice] = relationship(back_populates="lines")


class InvoicePayment(TenantScopedMixin, Base):
    __tablename__ = "invoice_payments"
    __table_args__ = (Index("ix_invoice_payments_invoice_paid_at", "invoice_id", "paid_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    method: Mapped[str] = mapped_column(String(30), default="bank_transfer", nullable=False)
    reference: Mapped[str | None] = mapped_column(String(160))
    note: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    invoice: Mapped[Invoice] = relationship(back_populates="payments")


class RecurringInvoice(TenantScopedMixin, Base):
    """Makes a new invoice from a source invoice every N months (subscriptions, rent, retainers)."""

    __tablename__ = "recurring_invoices"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    source_invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    interval_months: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    next_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    end_date: Mapped[date | None] = mapped_column(Date)
    auto_issue: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    auto_send: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_invoice_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("invoices.id", ondelete="SET NULL"))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow,
                                                 nullable=False)


class Expense(TenantScopedMixin, Base):
    """A purchase receipt or supplier invoice: the VAT paid on it is reclaimed in the VAT return."""

    __tablename__ = "expenses"
    __table_args__ = (Index("ix_expenses_company_date", "company_id", "expense_date"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    supplier: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    expense_date: Mapped[date] = mapped_column(Date, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(40), default="other", nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="EUR", nullable=False)
    total: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"), nullable=False)
    vat_amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"), nullable=False)
    vat_rate: Mapped[Decimal | None] = mapped_column(Numeric(7, 4))
    # "draft" while the values read from the receipt still need a look; "confirmed" counts in the VAT return.
    status: Mapped[str] = mapped_column(String(20), default="confirmed", nullable=False)
    file_key: Mapped[str | None] = mapped_column(String(512))
    file_name: Mapped[str | None] = mapped_column(String(255))
    file_type: Mapped[str | None] = mapped_column(String(80))
    read_text: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow,
                                                 nullable=False)


from app.models import seal_guard  # noqa: E402,F401  (database guard for sealed invoices)
