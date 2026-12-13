"""Validated request bodies for invoice generation."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, model_validator


class CustomerCreate(BaseModel):
    company_id: uuid.UUID
    name: str = Field(min_length=1, max_length=255)
    legal_name: str | None = Field(default=None, max_length=255)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=50)
    tax_number: str | None = Field(default=None, max_length=50)
    address: str | None = Field(default=None, max_length=255)
    postal_code: str | None = Field(default=None, max_length=30)
    city: str | None = Field(default=None, max_length=120)
    country: str | None = Field(default=None, max_length=80)
    notes: str | None = None


class CustomerUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    legal_name: str | None = Field(default=None, max_length=255)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=50)
    tax_number: str | None = Field(default=None, max_length=50)
    address: str | None = Field(default=None, max_length=255)
    postal_code: str | None = Field(default=None, max_length=30)
    city: str | None = Field(default=None, max_length=120)
    country: str | None = Field(default=None, max_length=80)
    notes: str | None = None
    is_archived: bool | None = None


class ProductCreate(BaseModel):
    company_id: uuid.UUID
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    unit: str = Field(default="unit", max_length=40)
    unit_price: Decimal = Field(ge=0, max_digits=18, decimal_places=4)
    tax_rate: Decimal = Field(default=Decimal("0"), ge=0, le=100, max_digits=7, decimal_places=4)
    currency: str = Field(min_length=3, max_length=3, pattern="^[A-Z]{3}$")


class ProductUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    unit: str | None = Field(default=None, max_length=40)
    unit_price: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    tax_rate: Decimal | None = Field(default=None, ge=0, le=100, max_digits=7, decimal_places=4)
    currency: str | None = Field(default=None, min_length=3, max_length=3, pattern="^[A-Z]{3}$")
    is_archived: bool | None = None


class InvoiceLineInput(BaseModel):
    product_id: uuid.UUID | None = None
    description: str = Field(min_length=1, max_length=2000)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    unit: str = Field(default="unit", max_length=40)
    unit_price: Decimal = Field(ge=0, max_digits=18, decimal_places=4)
    tax_rate: Decimal = Field(default=Decimal("0"), ge=0, le=100, max_digits=7, decimal_places=4)


class InvoiceCreate(BaseModel):
    company_id: uuid.UUID
    customer_id: uuid.UUID
    invoice_date: date
    due_date: date
    currency: str = Field(min_length=3, max_length=3, pattern="^[A-Z]{3}$")
    notes: str | None = None
    terms: str | None = None
    lines: list[InvoiceLineInput] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_dates(self):
        if self.due_date < self.invoice_date:
            raise ValueError("Due date cannot be before invoice date.")
        return self


class InvoiceUpdate(BaseModel):
    customer_id: uuid.UUID
    invoice_date: date
    due_date: date
    currency: str = Field(min_length=3, max_length=3, pattern="^[A-Z]{3}$")
    notes: str | None = None
    terms: str | None = None
    lines: list[InvoiceLineInput] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_dates(self):
        if self.due_date < self.invoice_date:
            raise ValueError("Due date cannot be before invoice date.")
        return self


class InvoicePaymentCreate(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    paid_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    method: Literal["bank_transfer", "cash", "other"] = "bank_transfer"
    reference: str | None = Field(default=None, max_length=160)
    note: str | None = None
