"""Edits waiting for a second approval, and the organisation setting that requires it."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.database import get_db
from app.core.security import get_current_user, require_role
from app.models import EditingJobItem, User
from app.schemas import ApprovalSettingIn
from app.services import approvals as approval_service
from app.services.audit import audit

router = APIRouter(prefix="/api/approvals", tags=["approvals"])


@router.get("")
def waiting(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    items = db.scalars(
        select(EditingJobItem).where(EditingJobItem.status == "awaiting_approval")
        .options(selectinload(EditingJobItem.document)).order_by(EditingJobItem.updated_at.desc())
    ).all()
    out = []
    for item in items:
        state = item.approval or {}
        doc = item.document
        fin = approval_service.financial_changes(item)
        out.append({
            "job_id": item.job_id, "item_id": item.id,
            "document": {"id": doc.id, "filename": doc.filename,
                         "company": {"id": doc.company.id, "name": doc.company.name} if doc.company else None},
            "submitted_by_name": state.get("submitted_by_name"), "submitted_at": state.get("submitted_at"),
            "mine": state.get("submitted_by_id") == str(user.id),
            "change_count": len([c for c in item.changes or [] if c.get("status") == "approved"]),
            "financial": [approval_service.change_summary(c) for c in fin],
        })
    return out


@router.get("/settings")
def get_settings(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return {**approval_service.get_setting(db), "approvers": approval_service.approver_count(db)}


@router.put("/settings")
def put_settings(body: ApprovalSettingIn, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_role("admin"))):
    out = approval_service.set_setting(db, body.enabled, user)
    audit(db, user, "settings.second_approval", "settings", approval_service.SETTING_KEY,
          summary=("Turned on" if body.enabled else "Turned off") + " second approval for financial edits",
          request=request)
    db.commit()
    return {**out, "approvers": approval_service.approver_count(db)}
