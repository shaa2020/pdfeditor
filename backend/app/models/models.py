"""Database models."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

JSONType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow,
                                                 nullable=False)


class Workspace(Base):
    """A customer tenant. Existing installation data is migrated into one workspace."""

    __tablename__ = "workspaces"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # users and workspaces point at each other: a named, separately created key lets both be created and dropped
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", use_alter=True, name="workspaces_created_by_id_fkey"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class TenantScopedMixin:
    """Workspace key shared by every row that contains customer data."""

    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"),
                                                     index=True, nullable=False)


class User(TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(255), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="editor")  # admin | editor | viewer
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserSession(Base):
    __tablename__ = "user_sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ip_address: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(512))

    user: Mapped[User] = relationship()


class PasswordResetToken(Base):
    """A one-time link to choose a new password. Only a keyed hash of the token is stored."""

    __tablename__ = "password_reset_tokens"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Company(TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "companies"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), index=True)
    legal_name: Mapped[str | None] = mapped_column(String(255))
    kvk_number: Mapped[str | None] = mapped_column(String(20), index=True)
    vat_number: Mapped[str | None] = mapped_column(String(30))
    address: Mapped[str | None] = mapped_column(String(255))
    postal_code: Mapped[str | None] = mapped_column(String(20))
    city: Mapped[str | None] = mapped_column(String(120), index=True)
    country: Mapped[str | None] = mapped_column(String(80))
    email: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(50))
    iban: Mapped[str | None] = mapped_column(String(40))
    bic: Mapped[str | None] = mapped_column(String(11))
    # The exact name on the bank account; the payee on invoices and in the QR code (defaults to the legal name).
    account_holder: Mapped[str | None] = mapped_column(String(70))
    # Print a SEPA payment QR code (IBAN, amount, invoice number) on invoices.
    payment_qr: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", nullable=False)
    # "link": the code opens the invoice's pay page (works with any phone camera); "bank": the EPC bank-app code
    payment_qr_kind: Mapped[str] = mapped_column(String(10), default="link", server_default="link", nullable=False)
    invoice_template: Mapped[str] = mapped_column(String(20), default="classic", server_default="classic",
                                                  nullable=False)
    # Online payments through the business's own Mollie account; the key is stored encrypted (app.core.crypto).
    mollie_key_enc: Mapped[str | None] = mapped_column(Text)
    # Automatic payment reminders: days after the due date, e.g. "7,14,30".
    reminders_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    reminder_days: Mapped[str] = mapped_column(String(40), default="7,14,30", server_default="7,14,30",
                                               nullable=False)
    website: Mapped[str | None] = mapped_column(String(255))
    legal_form: Mapped[str | None] = mapped_column(String(30))
    rsin: Mapped[str | None] = mapped_column(String(20))
    kor_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    invoice_language: Mapped[str] = mapped_column(String(5), default="nl", nullable=False)
    logo_key: Mapped[str | None] = mapped_column(String(512))
    logo_mime: Mapped[str | None] = mapped_column(String(50))
    # line-item column names this company's invoices use, e.g. {"Netto kg": "quantity"}
    table_columns: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    documents: Mapped[list[Document]] = relationship(back_populates="company")


class Document(TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "documents"
    __table_args__ = (
        Index("ix_documents_company_year_month", "company_id", "folder_year", "folder_month"),
        Index("ix_documents_status", "status"),
        Index("ix_documents_category", "category"),
        Index("ix_documents_created_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(255), index=True)
    original_filename: Mapped[str] = mapped_column(String(255))
    category: Mapped[str] = mapped_column(String(30), default="other")
    status: Mapped[str] = mapped_column(String(30), default="uploaded")
    invoice_number: Mapped[str | None] = mapped_column(String(100), index=True)
    invoice_date: Mapped[date | None] = mapped_column(Date, index=True)
    folder_year: Mapped[int] = mapped_column(Integer)
    folder_month: Mapped[int] = mapped_column(Integer)
    file_size: Mapped[int] = mapped_column(BigInteger, default=0)
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    is_scanned: Mapped[bool] = mapped_column(Boolean, default=False)
    needs_ocr: Mapped[bool] = mapped_column(Boolean, default=False)
    ocr_done: Mapped[bool] = mapped_column(Boolean, default=False)
    is_edited: Mapped[bool] = mapped_column(Boolean, default=False)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    analysis: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    ocr_data: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    ocr_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    field_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    validation: Mapped[list[Any] | None] = mapped_column(JSONType)
    warnings: Mapped[list[Any] | None] = mapped_column(JSONType)
    error: Mapped[str | None] = mapped_column(Text)
    current_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("document_versions.id", use_alter=True, name="fk_documents_current_version", ondelete="SET NULL")
    )
    uploaded_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    last_edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    company: Mapped[Company | None] = relationship(back_populates="documents")
    versions: Mapped[list[DocumentVersion]] = relationship(
        back_populates="document", foreign_keys="DocumentVersion.document_id", cascade="all, delete-orphan",
        order_by="DocumentVersion.version_number",
    )
    current_version: Mapped[DocumentVersion | None] = relationship(foreign_keys=[current_version_id],
                                                                    post_update=True)


class DocumentVersion(TenantScopedMixin, Base):
    __tablename__ = "document_versions"
    __table_args__ = (UniqueConstraint("document_id", "version_number", name="uq_document_version"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    version_number: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(20))  # original | edited | restored
    storage_key: Mapped[str] = mapped_column(String(512))
    file_size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    changes: Mapped[list[Any] | None] = mapped_column(JSONType)
    results: Mapped[list[Any] | None] = mapped_column(JSONType)
    rules_applied: Mapped[list[Any] | None] = mapped_column(JSONType)
    # who approved the edit: [{"step": "editor"|"second", "user_id", "name", "at"}]
    approvals: Mapped[list[Any] | None] = mapped_column(JSONType)
    # which figures changed and why: see services/calculation.py
    calculation: Mapped[list[Any] | None] = mapped_column(JSONType)
    note: Mapped[str | None] = mapped_column(Text)
    based_on_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    job_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, index=True)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    document: Mapped[Document] = relationship(back_populates="versions", foreign_keys=[document_id])
    created_by: Mapped[User | None] = relationship()


class DetectedFieldRecord(TenantScopedMixin, Base):
    __tablename__ = "detected_fields"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("document_versions.id", ondelete="CASCADE"), index=True)
    field_type: Mapped[str] = mapped_column(String(50), index=True)
    label: Mapped[str] = mapped_column(String(100))
    value: Mapped[str] = mapped_column(Text)
    page: Mapped[int] = mapped_column(Integer)
    rect: Mapped[list[float]] = mapped_column(JSONType)
    confidence: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(10))
    group: Mapped[str | None] = mapped_column(String(30))
    match: Mapped[dict[str, Any]] = mapped_column(JSONType)


class EditingJob(TimestampMixin, TenantScopedMixin, Base):
    """A unit of editing work. kind='single' for the single editor, 'bulk' for a batch."""

    __tablename__ = "editing_jobs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(10), index=True)
    name: Mapped[str] = mapped_column(String(255), default="")
    company_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("companies.id", ondelete="SET NULL"), index=True)
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    items: Mapped[list[EditingJobItem]] = relationship(back_populates="job", cascade="all, delete-orphan",
                                                       order_by="EditingJobItem.position")
    rules: Mapped[list[EditingRule]] = relationship(back_populates="job", cascade="all, delete-orphan",
                                                    order_by="EditingRule.position")
    company: Mapped[Company | None] = relationship()


class EditingJobItem(TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "editing_job_items"
    __table_args__ = (UniqueConstraint("job_id", "document_id", name="uq_job_document"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("editing_jobs.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    selected: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(30), default="ready")
    base_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    changes: Mapped[list[Any]] = mapped_column(JSONType, default=list)
    results: Mapped[list[Any] | None] = mapped_column(JSONType)
    rule_overrides: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    validation: Mapped[list[Any] | None] = mapped_column(JSONType)
    # second-person approval of financial edits (see services/approvals.py)
    approval: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    result_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    job: Mapped[EditingJob] = relationship(back_populates="items")
    document: Mapped[Document] = relationship()


class RuleTemplate(TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "rule_templates"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    rules: Mapped[list[EditingRule]] = relationship(back_populates="template", cascade="all, delete-orphan",
                                                    order_by="EditingRule.position")


class EditingRule(TenantScopedMixin, Base):
    __tablename__ = "editing_rules"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("editing_jobs.id", ondelete="CASCADE"), index=True)
    template_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rule_templates.id", ondelete="CASCADE"),
                                                          index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    find: Mapped[str] = mapped_column(Text)
    replace: Mapped[str] = mapped_column(Text, default="")
    case_sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    whole_word: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    scope: Mapped[str] = mapped_column(String(20), default="all")  # all | selected | company
    document_ids: Mapped[list[str]] = mapped_column(JSONType, default=list)
    company_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    job: Mapped[EditingJob | None] = relationship(back_populates="rules")
    template: Mapped[RuleTemplate | None] = relationship(back_populates="rules")


class AppSetting(TenantScopedMixin, Base):
    """Organisation-wide settings changed by admins in the app."""

    __tablename__ = "app_settings"
    __table_args__ = (PrimaryKeyConstraint("workspace_id", "key", name="pk_app_settings_workspace_key"),)

    key: Mapped[str] = mapped_column(String(80))
    value: Mapped[Any] = mapped_column(JSONType)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    updated_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class AuditLog(TenantScopedMixin, Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_entity", "entity_type", "entity_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    action: Mapped[str] = mapped_column(String(60), index=True)
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    company_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, index=True)
    summary: Mapped[str] = mapped_column(String(500), default="")
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    user: Mapped[User | None] = relationship()

