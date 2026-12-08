import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.database import get_db
from app.core.security import get_current_user
from app.models import AuditLog, Company, Document, EditingJob, EditingJobItem, User
from app.schemas import AuditOut, DocumentOut, Page

router = APIRouter(prefix="/api", tags=["dashboard"])


def audit_out(a: AuditLog) -> AuditOut:
    out = AuditOut.model_validate(a)
    out.user_name = (a.user.full_name or a.user.email) if a.user else "System"
    return out


@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    count = lambda stmt: db.scalar(stmt) or 0  # noqa: E731
    recent_uploads = db.scalars(select(Document).options(selectinload(Document.company))
                                .order_by(Document.created_at.desc()).limit(6)).all()
    recent_edits = db.scalars(select(Document).options(selectinload(Document.company))
                              .where(Document.is_edited.is_(True))
                              .order_by(Document.last_edited_at.desc().nulls_last()).limit(6)).all()
    activity = db.scalars(select(AuditLog).where(AuditLog.action.not_in(["user.login"]))
                          .order_by(AuditLog.created_at.desc()).limit(10)).all()
    status_rows = db.execute(select(Document.status, func.count(Document.id)).group_by(Document.status)).all()
    return {
        "stats": {
            "companies": count(select(func.count(Company.id))),
            "documents": count(select(func.count(Document.id))),
            "invoices": count(select(func.count(Document.id)).where(
                Document.category.in_(["sales_invoice", "purchase_invoice"]))),
            "edited": count(select(func.count(Document.id)).where(Document.is_edited.is_(True))),
            "pending_jobs": count(select(func.count(EditingJob.id)).where(
                EditingJob.status.in_(["draft", "processing"]), EditingJob.kind == "bulk")),
            "processing_items": count(select(func.count(EditingJobItem.id)).where(
                EditingJobItem.status.in_(["queued", "processing"]))),
            "needs_review": count(select(func.count(Document.id)).where(Document.status == "requires_review")),
        },
        "status_breakdown": {s: n for s, n in status_rows},
        "recent_uploads": [DocumentOut.model_validate(d) for d in recent_uploads],
        "recent_edits": [DocumentOut.model_validate(d) for d in recent_edits],
        "activity": [audit_out(a) for a in activity],
    }


@router.get("/audit", response_model=Page)
def audit_log(
    entity_type: str | None = None,
    entity_id: str | None = None,
    company_id: uuid.UUID | None = None,
    action: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    stmt = select(AuditLog)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    if company_id:
        stmt = stmt.where(AuditLog.company_id == company_id)
    if action:
        stmt = stmt.where(AuditLog.action.ilike(f"{action}%"))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(AuditLog.created_at.desc()).offset((page - 1) * page_size).limit(page_size))
    return Page(items=[audit_out(a) for a in rows], total=total, page=page, page_size=page_size)
