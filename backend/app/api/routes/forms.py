"""Filling in forms in the PDF editor: form fields, blanks on flat forms, ticks, letter boxes, "my details"."""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_item_or_404, get_job_or_404
from app.api.routes.jobs import _append, _editable_item, _save_changes
from app.core.database import get_db
from app.core.security import get_current_user, require_role
from app.models import AppSetting, EditingJobItem, User
from app.schemas import CombIn, FillBlankIn, FormAutofillIn, FormFillIn, FormFlattenIn, FormProfileIn, JobItemOut, MarkIn
from app.services import documents as doc_service
from app.services import editing, forms

router = APIRouter(tags=["forms"])

MARK_LABELS = {"check": "Tick", "cross": "Cross", "dot": "Dot", "circle": "Circle", "strike": "Strike-through"}


# ------------------------------------------------------------------ helpers


def _form_info(item: EditingJobItem) -> dict[str, Any]:
    data = editing.base_bytes(item)
    pdf, lines = doc_service.lines_for(item.document, data)
    pdf.close()
    info = forms.list_fields(data, lines)
    info["blanks"] = forms.detect_blanks(data, lines)
    return info


def _fill_change(field: dict[str, Any], value: str) -> dict[str, Any]:
    label = field["label"] or field["name"]
    shown = value
    if field["type"] == "checkbox":
        shown = "ticked" if forms._is_on(value) else "not ticked"
    elif field["type"] == "radio":
        shown = value
    return editing._base_change(
        field["page"], field["rect"], kind="form_fill", source="form", field_name=field["name"],
        field_type=field["type"], original_text=field["value"], new_text=value, field_label=f"{label}: {shown}"[:120],
        mode="form")


def _upsert_fills(item: EditingJobItem, fields: list[dict[str, Any]], values: dict[str, str],
                  status: str = "pending") -> list[dict[str, Any]]:
    """Set form field values: one change per field, replaced when the field is filled in again."""
    by_name: dict[str, dict[str, Any]] = {}
    for f in fields:
        by_name.setdefault(f["name"], f)
    changes = [dict(c) for c in item.changes or []]
    for name, value in values.items():
        field = by_name.get(name)
        if field is None:
            raise HTTPException(400, f"The form has no field called {name!r}.")
        if field["readonly"]:
            raise HTTPException(400, f"{field['label'] or name} is read-only in this form.")
        if field["type"] in ("signature", "button", "unknown"):
            raise HTTPException(400, "Sign this field with a signature picture instead.")
        if field["type"] in ("combobox", "listbox") and value and field["options"] \
                and value not in field["options"] and not field.get("editable_choice"):
            raise HTTPException(400, f"Pick one of the options for {field['label'] or name}.")
        if field["type"] == "radio":
            states = {f["on_state"] for f in fields if f["name"] == name and f["on_state"]}
            if value not in states and value not in ("", forms.OFF):
                raise HTTPException(400, f"Pick one of the options for {field['label'] or name}.")
            if field["type"] == "radio":  # the change marks the chosen button
                field = next((f for f in fields if f["name"] == name and f["on_state"] == value), field)
        if field["type"] == "checkbox":
            value = "Yes" if forms._is_on(value) else forms.OFF
        changes = [c for c in changes if not (c.get("kind") == "form_fill" and c.get("field_name") == name)]
        original = field["value"]
        if field["type"] == "radio":
            original = next((f["value"] for f in fields if f["name"] == name and f["value"] != forms.OFF), forms.OFF)
        if value == original:
            continue  # back to what the form says: no change needed
        change = _fill_change({**field, "value": original}, value)
        change["status"] = status
        changes.append(change)
    return changes


def _blank_change(item: EditingJobItem, b: dict[str, Any], value: str) -> dict[str, Any]:
    """The change that writes ``value`` into a blank of a flat form (raises ValueError when it can't)."""
    import pymupdf

    from app.services.editing import pymupdf_text_width

    rect = pymupdf.Rect(b["rect"])
    label = (b.get("label") or "").strip()
    if b["kind"] == "checkbox":
        s = min(rect.width, rect.height)
        box = pymupdf.Rect(rect.x0 + s * 0.08, rect.y0 + s * 0.08, rect.x1 - s * 0.08, rect.y1 - s * 0.08)
        change = editing.change_graphic(item, "mark", b["page"], list(box), mark="check", stamp_color="black")
        if label:
            change["field_label"] = f"Tick: {label}"[:120]
    elif b["kind"] == "comb":
        cells = int(b.get("cells") or 1)
        change = editing.change_graphic(item, "comb", b["page"], b["rect"], new_text=value[:cells],
                                        comb_cells=cells, stamp_color="black")
        if label:
            change["field_label"] = f"{label}: {value[:cells]}"[:120]
    else:
        size = float(b.get("font_size") or max(7.0, min(11.0, rect.height * 0.62)))
        first = value.split("\n")[0]
        while size > 6 and pymupdf_text_width(first, size) > rect.width - 4:
            size -= 0.5
        x, y = forms.text_spot({**b, "rect": list(rect)}, size)
        change = editing.change_insert_text(item, b["page"], x, y, value, font="Helvetica", size=size,
                                            color=0, bold=False, italic=False)
        if label:
            change["field_label"] = f"{label}: {value}"[:120]
    change["form_target"] = [round(v, 2) for v in rect]
    return change


def _same_target(c: dict[str, Any], page: int, rect: list[float]) -> bool:
    t = c.get("form_target")
    return bool(t) and c.get("page") == page and all(abs(a - b) < 0.6 for a, b in zip(t, rect))


# ------------------------------------------------------------------ fields and blanks


@router.get("/api/jobs/{job_id}/items/{item_id}/form")
def item_form(job_id: uuid.UUID, item_id: uuid.UUID, db: Session = Depends(get_db),
              _: User = Depends(get_current_user)):
    """The form's fillable fields and the blanks found on its pages."""
    item = get_item_or_404(db, get_job_or_404(db, job_id), item_id)
    return _form_info(item)


@router.post("/api/jobs/{job_id}/items/{item_id}/changes/form-fill", response_model=JobItemOut)
def fill_fields(job_id: uuid.UUID, item_id: uuid.UUID, body: FormFillIn, db: Session = Depends(get_db),
                _: User = Depends(require_role("editor"))):
    item = _editable_item(db, job_id, item_id)
    data = editing.base_bytes(item)
    fields = forms.list_fields(data)["fields"]
    _save_changes(item, _upsert_fills(item, fields, {f.name: f.value for f in body.fields}))
    db.commit()
    return item


@router.post("/api/jobs/{job_id}/items/{item_id}/changes/form-flatten", response_model=JobItemOut)
def flatten_form(job_id: uuid.UUID, item_id: uuid.UUID, body: FormFlattenIn, db: Session = Depends(get_db),
                 _: User = Depends(require_role("editor"))):
    """Make the filled-in values part of the page, so they can't be changed in a PDF reader."""
    item = _editable_item(db, job_id, item_id)
    changes = [c for c in item.changes or [] if c.get("kind") != "form_flatten"]
    if body.on:
        changes.append(editing._base_change(0, [0, 0, 0, 0], kind="form_flatten", source="form", mode="form",
                                            field_label="Flatten the form (values become part of the page)"))
    _save_changes(item, changes)
    db.commit()
    return item


@router.post("/api/jobs/{job_id}/items/{item_id}/changes/fill-blank", response_model=JobItemOut)
def fill_blank(job_id: uuid.UUID, item_id: uuid.UUID, body: FillBlankIn, db: Session = Depends(get_db),
               _: User = Depends(require_role("editor"))):
    """Write into (or tick, or clear) a blank found on a flat form. Filling it again replaces what was there."""
    item = _editable_item(db, job_id, item_id)
    rect = [round(v, 2) for v in body.rect]
    changes = [dict(c) for c in item.changes or [] if not _same_target(c, body.page, rect)]
    value = body.value if body.kind in ("line", "box") else body.value.strip()
    if body.kind == "comb":
        value = value.replace(" ", "") if len(value) > (body.cells or 1) else value
    if value.strip():
        try:
            change = _blank_change(item, {"kind": body.kind, "page": body.page, "rect": rect, "label": body.label,
                                          "font_size": body.font_size, "cells": body.cells}, value)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        changes.append(change)
    _save_changes(item, changes)
    db.commit()
    return item


@router.post("/api/jobs/{job_id}/items/{item_id}/changes/mark", response_model=JobItemOut)
def add_mark(job_id: uuid.UUID, item_id: uuid.UUID, body: MarkIn, db: Session = Depends(get_db),
             _: User = Depends(require_role("editor"))):
    item = _editable_item(db, job_id, item_id)
    try:
        change = editing.change_graphic(item, "mark", body.page, body.rect, mark=body.mark, stamp_color=body.color)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return _append(db, item, change)


@router.post("/api/jobs/{job_id}/items/{item_id}/changes/comb", response_model=JobItemOut)
def add_comb(job_id: uuid.UUID, item_id: uuid.UUID, body: CombIn, db: Session = Depends(get_db),
             _: User = Depends(require_role("editor"))):
    """Text written one character per box (postcodes, IBANs, dates on official forms)."""
    item = _editable_item(db, job_id, item_id)
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "Type something to write in the boxes.")
    try:
        change = editing.change_graphic(item, "comb", body.page, body.rect, new_text=text[: body.cells],
                                        comb_cells=body.cells, stamp_color=body.color)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return _append(db, item, change)


# ------------------------------------------------------------------ my details


def _profile_key(user: User) -> str:
    return f"form_profile:{user.id}"


def _get_profile(db: Session, user: User) -> dict[str, Any]:
    row = db.scalar(select(AppSetting).where(AppSetting.key == _profile_key(user)))
    value = row.value if row and isinstance(row.value, dict) else {}
    return {"values": {k: str(v) for k, v in (value.get("values") or {}).items() if k in forms.PROFILE_KEYS},
            "extra": [e for e in value.get("extra") or [] if isinstance(e, dict)]}


@router.get("/api/form-profile")
def get_form_profile(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The signed-in user's own details for filling in forms. Only they can see them."""
    return {**_get_profile(db, user), "keys": list(forms.PROFILE_KEYS)}


@router.put("/api/form-profile")
def put_form_profile(body: FormProfileIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    values = {k: v.strip()[:300] for k, v in body.values.items() if k in forms.PROFILE_KEYS and v.strip()}
    extra = [{"label": e.label.strip(), "value": e.value.strip()} for e in body.extra
             if e.label.strip() and e.value.strip()]
    row = db.scalar(select(AppSetting).where(AppSetting.key == _profile_key(user)))
    if row is None:
        row = AppSetting(key=_profile_key(user))
        db.add(row)
    row.value = {"values": values, "extra": extra}
    row.updated_by_id = user.id
    db.commit()
    return {"values": values, "extra": extra, "keys": list(forms.PROFILE_KEYS)}


@router.post("/api/jobs/{job_id}/items/{item_id}/form-autofill")
def autofill(job_id: uuid.UUID, item_id: uuid.UUID, body: FormAutofillIn, db: Session = Depends(get_db),
             user: User = Depends(require_role("editor"))):
    """Fill in every field and blank whose label matches the user's saved details. The values are added as
    changes to review, like any other edit."""
    item = _editable_item(db, job_id, item_id)
    profile = _get_profile(db, user)
    flat = {**profile["values"], "extra": profile["extra"]}
    info = _form_info(item)
    filled: list[dict[str, str]] = []
    missing: list[str] = []

    values: dict[str, str] = {}
    already = {c.get("field_name") for c in item.changes or [] if c.get("kind") == "form_fill"
               and c.get("status") != "rejected"}
    for f in info["fields"]:
        if f["type"] != "text" or f["readonly"] or f["name"] in values:
            continue
        if not body.overwrite and (f["value"] or f["name"] in already):
            continue
        key, value = forms.value_for(f["label"], flat, body.date_format)
        if key and value:
            if f.get("maxlen") and len(value) > f["maxlen"]:
                value = value[: f["maxlen"]]
            values[f["name"]] = value
            filled.append({"label": f["label"], "key": key, "value": value})
        elif key and key not in missing and key != "extra":
            missing.append(key)
    changes = _upsert_fills(item, info["fields"], values) if values else [dict(c) for c in item.changes or []]

    if body.blanks:
        import pymupdf

        taken = [(c["page"], pymupdf.Rect(c.get("form_target") or c["rect"])) for c in changes
                 if c.get("status") != "rejected" and c.get("kind") not in ("form_fill", "form_flatten")]
        for b in info["blanks"]:
            if b["kind"] not in ("line", "box", "comb"):
                continue
            rect = pymupdf.Rect(b["rect"])
            if any(p == b["page"] and (rect & r).get_area() > min(rect.get_area(), r.get_area()) * 0.2
                   for p, r in taken):
                continue
            key, value = forms.value_for(b["label"], flat, body.date_format)
            if not key or not value:
                if key and key not in missing and key != "extra":
                    missing.append(key)
                continue
            if b["kind"] == "comb":
                value = value.replace(" ", "")
            try:
                change = _blank_change(item, b, value)
            except ValueError:
                continue
            changes.append(change)
            taken.append((b["page"], rect))
            filled.append({"label": b["label"], "key": key, "value": value})
    _save_changes(item, changes)
    db.commit()
    db.refresh(item)
    return {"item": JobItemOut.model_validate(item).model_dump(mode="json"), "filled": filled,
            "missing": missing}
