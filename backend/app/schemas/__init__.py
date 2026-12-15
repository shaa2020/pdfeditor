"""Pydantic request/response schemas."""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.services.invoice_themes import THEMES


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------- auth


def _strong_password(v: str) -> str:
    if not (re.search(r"[A-Za-z]", v) and re.search(r"\d", v)):
        raise ValueError("Password must contain letters and numbers.")
    return v


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    full_name: str = Field(default="", max_length=255)
    workspace_name: str = Field(default="", max_length=200)

    @field_validator("password")
    @classmethod
    def strong(cls, v: str) -> str:
        return _strong_password(v)


class ForgotPasswordIn(BaseModel):
    email: EmailStr


class ResetPasswordIn(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=10, max_length=128)

    @field_validator("password")
    @classmethod
    def strong(cls, v: str) -> str:
        return _strong_password(v)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class UserOut(ORM):
    id: uuid.UUID
    email: str
    full_name: str
    role: str
    is_active: bool
    created_at: datetime
    last_login_at: datetime | None = None


class UserCreateIn(RegisterIn):
    role: Literal["admin", "editor", "viewer"] = "editor"


class UserUpdateIn(BaseModel):
    full_name: str | None = None
    role: Literal["admin", "editor", "viewer"] | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=10, max_length=128)


# ---------------------------------------------------------------- companies

IBAN_CLEAN = re.compile(r"\s+")


class CompanyIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    legal_name: str | None = Field(default=None, max_length=255)
    kvk_number: str | None = Field(default=None, max_length=20)
    vat_number: str | None = Field(default=None, max_length=30)
    address: str | None = Field(default=None, max_length=255)
    postal_code: str | None = Field(default=None, max_length=20)
    city: str | None = Field(default=None, max_length=120)
    country: str | None = Field(default=None, max_length=80)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=50)
    iban: str | None = Field(default=None, max_length=40)
    bic: str | None = Field(default=None, max_length=11)
    account_holder: str | None = Field(default=None, max_length=70)
    payment_qr: bool = True
    payment_qr_kind: Literal["link", "bank"] = "link"
    invoice_template: str = Field(default="classic", max_length=20)
    reminders_enabled: bool = False
    reminder_days: str = Field(default="7,14,30", max_length=40)
    website: str | None = Field(default=None, max_length=255)
    legal_form: Literal["zzp", "eenmanszaak", "vof", "maatschap", "cv", "bv", "nv", "stichting", "vereniging",
                        "cooperatie", "foreign", "other"] | None = None
    rsin: str | None = Field(default=None, max_length=20)
    kor_enabled: bool = False
    invoice_language: Literal["nl", "en"] = "nl"

    @field_validator("*", mode="before")
    @classmethod
    def empty_to_none(cls, v: Any) -> Any:
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v

    @field_validator("kvk_number")
    @classmethod
    def check_kvk(cls, v: str | None) -> str | None:
        if v and not re.fullmatch(r"\d{8}", v):
            raise ValueError("KVK number must be 8 digits.")
        return v

    @field_validator("rsin")
    @classmethod
    def check_rsin(cls, v: str | None) -> str | None:
        if v:
            v = re.sub(r"\D", "", v)
            if len(v) != 9:
                raise ValueError("RSIN must be 9 digits.")
        return v

    @field_validator("account_holder")
    @classmethod
    def check_account_holder(cls, v: str | None) -> str | None:
        return " ".join(v.split()) or None if v else None

    @field_validator("iban")
    @classmethod
    def check_iban(cls, v: str | None) -> str | None:
        if not v:
            return v
        from app.services.fields import _iban_valid

        v = IBAN_CLEAN.sub("", v).upper()
        if not _iban_valid(v):
            raise ValueError("IBAN is not valid.")
        return v

    @field_validator("reminder_days")
    @classmethod
    def check_reminder_days(cls, v: str) -> str:
        try:
            days = sorted({int(x) for x in v.replace(";", ",").split(",") if x.strip()})
        except ValueError:
            raise ValueError("Reminder days are whole numbers, e.g. 7,14,30.") from None
        if not days or len(days) > 5 or days[0] < 1 or days[-1] > 365:
            raise ValueError("Give 1 to 5 reminder days between 1 and 365, e.g. 7,14,30.")
        return ",".join(str(d) for d in days)

    @field_validator("invoice_template")
    @classmethod
    def check_template(cls, v: str) -> str:
        if v not in THEMES:
            raise ValueError(f"Unknown invoice design. Choose one of: {', '.join(THEMES)}.")
        return v

    @field_validator("bic")
    @classmethod
    def check_bic(cls, v: str | None) -> str | None:
        if not v:
            return v
        v = v.replace(" ", "").upper()
        if not re.fullmatch(r"[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?", v):
            raise ValueError("BIC must be 8 or 11 characters, for example ABNANL2A.")
        return v

    @field_validator("website")
    @classmethod
    def check_website(cls, v: str | None) -> str | None:
        if v and not re.match(r"^https?://", v):
            v = "https://" + v
        return v


class CompanyOut(ORM):
    id: uuid.UUID
    name: str
    legal_name: str | None
    kvk_number: str | None
    vat_number: str | None
    address: str | None
    postal_code: str | None
    city: str | None
    country: str | None
    email: str | None
    phone: str | None
    iban: str | None
    bic: str | None = None
    account_holder: str | None = None
    payment_qr: bool = True
    payment_qr_kind: Literal["link", "bank"] = "link"
    invoice_template: str = "classic"
    reminders_enabled: bool = False
    reminder_days: str = "7,14,30"
    online_payments: bool = False
    online_payments_mode: str | None = None
    website: str | None
    legal_form: str | None = None
    rsin: str | None = None
    kor_enabled: bool = False
    invoice_language: str = "nl"
    has_logo: bool = False
    table_columns: dict[str, str] | None = None
    created_at: datetime
    updated_at: datetime
    document_count: int = 0
    edited_count: int = 0
    invoice_count: int = 0


# ---------------------------------------------------------------- documents


class CompanyRef(ORM):
    id: uuid.UUID
    name: str


class DocumentOut(ORM):
    id: uuid.UUID
    filename: str
    original_filename: str
    company: CompanyRef | None
    company_id: uuid.UUID | None
    category: str
    status: str
    invoice_number: str | None
    invoice_date: date | None
    folder_year: int
    folder_month: int
    file_size: int
    page_count: int
    is_scanned: bool
    needs_ocr: bool
    ocr_done: bool
    is_edited: bool
    created_at: datetime
    updated_at: datetime
    last_edited_at: datetime | None
    current_version_id: uuid.UUID | None
    warnings: list[Any] | None = None
    error: str | None = None


class VersionOut(ORM):
    id: uuid.UUID
    version_number: int
    kind: str
    file_size: int
    page_count: int
    note: str | None
    created_at: datetime
    based_on_version_id: uuid.UUID | None
    job_id: uuid.UUID | None
    changes: list[Any] | None = None
    results: list[Any] | None = None
    rules_applied: list[Any] | None = None
    approvals: list[Any] | None = None
    calculation: list[Any] | None = None
    created_by_name: str | None = None


class FieldOut(ORM):
    id: uuid.UUID
    field_type: str
    label: str
    value: str
    page: int
    rect: list[float]
    confidence: float
    source: str
    group: str | None


class DocumentDetail(DocumentOut):
    versions: list[VersionOut]
    fields: list[FieldOut]
    validation: list[Any] | None
    field_summary: dict[str, Any] | None
    ocr_summary: dict[str, Any] | None
    analysis: dict[str, Any] | None


class DocumentUpdateIn(BaseModel):
    filename: str | None = Field(default=None, min_length=1, max_length=200)
    category: Literal["sales_invoice", "purchase_invoice", "quotation", "receipt", "contract", "other"] | None = None


class MoveIn(BaseModel):
    company_id: uuid.UUID | None


class IdsIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=1000)
    version: Literal["current", "original", "edited"] = "current"


class UploadResult(BaseModel):
    filename: str
    ok: bool
    document: DocumentOut | None = None
    error: str | None = None
    duplicate_of: uuid.UUID | None = None


# ---------------------------------------------------------------- editing


class RuleIn(BaseModel):
    id: str | None = None
    find: str = Field(min_length=1, max_length=1000)
    replace: str = Field(default="", max_length=1000)
    case_sensitive: bool = False
    whole_word: bool = False
    enabled: bool = True
    scope: Literal["all", "selected", "company"] = "all"
    document_ids: list[uuid.UUID] = []
    company_id: uuid.UUID | None = None


class RuleOut(ORM):
    id: uuid.UUID
    find: str
    replace: str
    case_sensitive: bool
    whole_word: bool
    enabled: bool
    scope: str
    document_ids: list[str]
    company_id: uuid.UUID | None
    position: int


class JobCreateIn(BaseModel):
    kind: Literal["single", "bulk"]
    name: str = Field(default="", max_length=255)
    company_id: uuid.UUID | None = None
    document_ids: list[uuid.UUID] = []


class JobItemOut(ORM):
    id: uuid.UUID
    document_id: uuid.UUID
    document: DocumentOut
    position: int
    selected: bool
    status: str
    changes: list[Any]
    results: list[Any] | None
    rule_overrides: dict[str, Any]
    validation: list[Any] | None
    approval: dict[str, Any] | None = None
    error: str | None
    attempts: int
    result_version_id: uuid.UUID | None
    base_version_id: uuid.UUID | None


class JobOut(ORM):
    id: uuid.UUID
    kind: str
    name: str
    company_id: uuid.UUID | None
    company: CompanyRef | None
    status: str
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None
    counts: dict[str, int] = {}
    created_by_name: str | None = None


class JobDetail(JobOut):
    items: list[JobItemOut]
    rules: list[RuleOut]


class FieldChangeIn(BaseModel):
    field_id: uuid.UUID
    new_value: str = Field(max_length=1000)


class RegionChangeIn(BaseModel):
    page: int = Field(ge=0)
    rect: list[float] = Field(min_length=4, max_length=4)
    new_text: str = Field(max_length=1000)
    mode: Literal["auto", "native", "overlay"] = "auto"


class FindReplaceIn(BaseModel):
    find: str = Field(min_length=1, max_length=1000)
    replace: str = Field(default="", max_length=1000)
    case_sensitive: bool = False
    whole_word: bool = False


class ChangeUpdateIn(BaseModel):
    status: Literal["pending", "approved", "rejected"] | None = None
    new_text: str | None = Field(default=None, max_length=1000)
    align: Literal["auto", "left", "right", "center"] | None = None
    mode: Literal["auto", "native", "overlay"] | None = None
    dx: float | None = Field(default=None, ge=-200, le=200)
    dy: float | None = Field(default=None, ge=-200, le=200)
    # with dx/dy: move only this part (column) of an added line instead of the whole change
    cell: str | None = Field(default=None, max_length=100)
    font_size: float | None = Field(default=None, ge=0, le=96)
    style_override: StyleOverrideIn | None = None
    rect: list[float] | None = Field(default=None, min_length=4, max_length=4)
    stamp_color: Literal["red", "green", "blue", "black"] | None = None
    mark: Literal["check", "cross", "dot", "circle", "strike"] | None = None


class StyleOverrideIn(BaseModel):
    font: str | None = Field(default=None, max_length=80)
    bold: bool | None = None
    italic: bool | None = None
    color: int | None = Field(default=None, ge=0, le=0xFFFFFF)
    size: float | None = Field(default=None, ge=0, le=96)


class InsertTextIn(BaseModel):
    page: int = Field(ge=0)
    x: float
    y: float  # baseline
    text: str = Field(min_length=1, max_length=1000)
    font: str = Field(default="Helvetica", max_length=80)
    size: float = Field(default=10, gt=2, le=96)
    color: int = Field(default=0, ge=0, le=0xFFFFFF)
    bold: bool = False
    italic: bool = False


class GraphicIn(BaseModel):
    page: int = Field(ge=0)
    rect: list[float] = Field(min_length=4, max_length=4)


class StampIn(GraphicIn):
    text: str = Field(min_length=1, max_length=40)
    color: Literal["red", "green", "blue", "black"] = "red"


class ImageIn(GraphicIn):
    data_url: str = Field(max_length=6_000_000)  # base64 PNG/JPEG, already downscaled by the browser
    cover: bool = False  # white out what's underneath first (replacing a logo)
    keep_proportion: bool = True
    label: str = Field(default="Image", max_length=40)


class FormFillValueIn(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    value: str = Field(default="", max_length=2000)


class FormFillIn(BaseModel):
    fields: list[FormFillValueIn] = Field(min_length=1, max_length=500)


class FormFlattenIn(BaseModel):
    on: bool = True


class MarkIn(GraphicIn):
    mark: Literal["check", "cross", "dot", "circle", "strike"] = "check"
    color: Literal["red", "green", "blue", "black"] = "black"


class CombIn(GraphicIn):
    text: str = Field(default="", max_length=200)
    cells: int = Field(ge=1, le=200)
    color: Literal["red", "green", "blue", "black"] = "black"


class FillBlankIn(GraphicIn):
    kind: Literal["line", "box", "checkbox", "comb"]
    value: str = Field(default="", max_length=1000)  # for a tick box: "" = clear, anything else = tick
    font_size: float | None = Field(default=None, gt=2, le=48)
    cells: int | None = Field(default=None, ge=1, le=200)
    label: str = Field(default="", max_length=120)


class FormAutofillIn(BaseModel):
    overwrite: bool = False  # also replace values already filled in
    blanks: bool = True  # also write on the blank lines and boxes of a flat form
    date_format: Literal["%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%m/%d/%Y", "%d.%m.%Y"] = "%d-%m-%Y"


class FormProfileExtraIn(BaseModel):
    label: str = Field(max_length=80)
    value: str = Field(max_length=300)


class FormProfileIn(BaseModel):
    values: dict[str, str] = Field(default_factory=dict)
    extra: list[FormProfileExtraIn] = Field(default_factory=list, max_length=50)


class ChangesReplaceIn(BaseModel):
    changes: list[Any] = Field(max_length=2000)


class BulkDecisionIn(BaseModel):
    status: Literal["approved", "rejected", "pending"]
    change_ids: list[str] | None = None
    only_unflagged: bool = False


class SecondApprovalIn(BaseModel):
    decision: Literal["approve", "return"]
    note: str | None = Field(default=None, max_length=500)


class ApprovalSettingIn(BaseModel):
    enabled: bool


class ProcessIn(BaseModel):
    item_ids: list[uuid.UUID] | None = None


class ItemUpdateIn(BaseModel):
    selected: bool | None = None
    rule_overrides: dict[str, Any] | None = None


class AssignCompanyIn(BaseModel):
    item_ids: list[uuid.UUID]
    company_id: uuid.UUID | None


class TemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    rules: list[RuleIn] = []


class TemplateOut(ORM):
    id: uuid.UUID
    name: str
    description: str | None
    created_at: datetime
    rules: list[RuleOut]


class AuditOut(ORM):
    id: uuid.UUID
    action: str
    entity_type: str
    entity_id: str | None
    company_id: uuid.UUID | None
    summary: str
    details: dict[str, Any] | None
    created_at: datetime
    user_name: str | None = None


class Page(BaseModel):
    items: list[Any]
    total: int
    page: int
    page_size: int
