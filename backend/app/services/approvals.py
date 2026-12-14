"""Second-person approval ("four eyes") for financial edits.

An edit that changes an amount, VAT figure, IBAN, BIC or VAT number is not saved
when its editor clicks Save: it waits until a different user with edit rights
approves it. Both approvals are stored on the new version and in the audit log.

The rule is an organisation setting (on by default). While only one person can
edit, it cannot be satisfied, so edits save directly and the editor is told why.
"""

from __future__ import annotations

import re
import uuid
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AppSetting, EditingJobItem, User
from app.services.fields import AMOUNT_VALUE, IBAN_RE, VAT_RE
from app.services.validation import parse_amount

SETTING_KEY = "second_approval"
FINANCIAL_FIELDS = {
    "subtotal", "vat_amount", "total", "vat_percentage", "line_item_amount", "line_item_unit_price",
    "line_item_quantity", "iban", "bic", "vat_number",
}
_AMOUNT = re.compile(AMOUNT_VALUE)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def user_name(user: User | None) -> str | None:
    return (user.full_name or user.email) if user else None


# ---------------------------------------------------------------- setting


def get_setting(db: Session) -> dict[str, Any]:
    row = db.scalar(select(AppSetting).where(AppSetting.key == SETTING_KEY))
    value = row.value if row and isinstance(row.value, dict) else {}
    return {"enabled": bool(value.get("enabled", True))}


def set_setting(db: Session, enabled: bool, user: User) -> dict[str, Any]:
    row = db.scalar(select(AppSetting).where(AppSetting.key == SETTING_KEY))
    if row is None:
        row = AppSetting(key=SETTING_KEY)
        db.add(row)
    row.value = {"enabled": enabled}
    row.updated_by_id = user.id
    return {"enabled": enabled}


def approver_count(db: Session, exclude: uuid.UUID | None = None) -> int:
    """Active users, other than `exclude`, who may approve edits."""
    stmt = select(func.count()).select_from(User).where(User.is_active.is_(True), User.role.in_(["editor", "admin"]))
    if exclude:
        stmt = stmt.where(User.id != exclude)
    return db.scalar(stmt) or 0


# ---------------------------------------------------------------- what counts as financial


def _amounts(text: str) -> Counter:
    return Counter(v for v in (parse_amount(m.group(1)) for m in _AMOUNT.finditer(text or "")) if v is not None)


def _ids(pattern: re.Pattern[str], text: str) -> set[str]:
    return {re.sub(r"\s", "", m.group(1)) for m in pattern.finditer((text or "").upper())}


def is_financial(change: dict[str, Any]) -> bool:
    if change.get("kind") == "add_line":  # a new invoice line adds an amount
        v = change.get("line_values") or {}
        return any(v.get(k) for k in ("amount", "unit_price", "quantity")) or bool(_amounts(change.get("new_text") or ""))
    if change.get("kind") not in (None, "text"):
        return False
    if change.get("field_type") in FINANCIAL_FIELDS or change.get("auto") == "totals":
        return True
    old, new = change.get("original_text") or "", change.get("new_text") or ""
    if old == new:
        return False
    if _ids(IBAN_RE, old) != _ids(IBAN_RE, new) or _ids(VAT_RE, old) != _ids(VAT_RE, new):
        return True
    return _amounts(old) != _amounts(new)


def mark_financial(changes: list[dict[str, Any]]) -> None:
    for c in changes:
        c["financial"] = is_financial(c)


def financial_changes(item: EditingJobItem) -> list[dict[str, Any]]:
    return [c for c in item.changes or [] if c.get("status") == "approved" and is_financial(c)]


def requirement(db: Session, item: EditingJobItem, user: User) -> dict[str, Any]:
    """Whether saving this item needs a second approval, and why not if it doesn't."""
    fin = financial_changes(item)
    setting = get_setting(db)
    out = {"enabled": setting["enabled"], "financial_ids": [c["id"] for c in fin], "required": False,
           "paused_reason": None}
    if not fin or not setting["enabled"]:
        return out
    if approver_count(db, exclude=user.id) == 0:
        out["paused_reason"] = ("Nobody else can approve edits yet, so financial edits are saved without a second "
                                "approval. Add another editor in Settings to turn this check on.")
        return out
    out["required"] = True
    return out


LABELS = {"iban": "IBAN", "bic": "BIC", "vat_number": "VAT number", "vat_amount": "VAT amount",
          "vat_percentage": "VAT rate", "line_item_amount": "Line amount", "line_item_unit_price": "Unit price",
          "line_item_quantity": "Quantity"}


def change_summary(c: dict[str, Any]) -> dict[str, Any]:
    ftype = c.get("field_type")
    label = c.get("field_label") or LABELS.get(ftype or "") or (ftype or "").replace("_", " ").capitalize() \
        or f"Text on page {c.get('page', 0) + 1}"
    return {"id": c["id"], "label": label,
            "from": c.get("original_text", ""), "to": c.get("new_text", ""), "page": c.get("page", 0)}

