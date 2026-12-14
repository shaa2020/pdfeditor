import io
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import get_company_or_404, stream_bytes
from app.core.database import get_db
from app.core.security import get_current_user, require_role
from app.models import Company, Document, Invoice, User
from app.schemas import CompanyIn, CompanyOut
from app.services import documents as doc_service
from app.services.audit import audit
from app.services.storage import get_storage
from app.services.zips import build_zip

router = APIRouter(prefix="/api/companies", tags=["companies"])

LOGO_TYPES = {b"\x89PNG": "image/png", b"\xff\xd8\xff": "image/jpeg", b"GIF8": "image/gif", b"RIFF": "image/webp"}


def _counts(db: Session, ids: list[uuid.UUID]) -> dict[uuid.UUID, tuple[int, int, int]]:
    if not ids:
        return {}
    rows = db.execute(
        select(
            Document.company_id,
            func.count(Document.id),
            func.sum(case((Document.is_edited.is_(True), 1), else_=0)),
            func.sum(case((Document.category.in_(["sales_invoice", "purchase_invoice"]), 1), else_=0)),
        ).where(Document.company_id.in_(ids)).group_by(Document.company_id)
    ).all()
    return {r[0]: (r[1], int(r[2] or 0), int(r[3] or 0)) for r in rows}


def _out(c: Company, counts: dict) -> CompanyOut:
    out = CompanyOut.model_validate(c)
    out.has_logo = bool(c.logo_key)
    from app.api.routes.payments import online_payments_state

    for key, value in online_payments_state(c).items():
        setattr(out, key, value)
    out.document_count, out.edited_count, out.invoice_count = counts.get(c.id, (0, 0, 0))
    return out


@router.get("", response_model=list[CompanyOut])
def list_companies(
    q: str | None = None,
    city: str | None = None,
    country: str | None = None,
    has_documents: bool | None = None,
    sort: str = Query("name", pattern="^(name|created_at|documents)$"),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    stmt = select(Company)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Company.name.ilike(like), Company.legal_name.ilike(like), Company.kvk_number.ilike(like),
                              Company.vat_number.ilike(like), Company.city.ilike(like)))
    if city:
        stmt = stmt.where(Company.city.ilike(city))
    if country:
        stmt = stmt.where(Company.country.ilike(country))
    stmt = stmt.order_by(Company.created_at.desc() if sort == "created_at" else func.lower(Company.name))
    companies = db.scalars(stmt).all()
    counts = _counts(db, [c.id for c in companies])
    result = [_out(c, counts) for c in companies]
    if has_documents is not None:
        result = [c for c in result if (c.document_count > 0) == has_documents]
    if sort == "documents":
        result.sort(key=lambda c: -c.document_count)
    return result


@router.post("", response_model=CompanyOut, status_code=201)
def create_company(body: CompanyIn, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_role("editor"))):
    if db.scalar(select(Company).where(func.lower(Company.name) == body.name.lower())):
        raise HTTPException(409, "A company with this name already exists.")
    company = Company(**body.model_dump(), created_by_id=user.id)
    db.add(company)
    db.flush()
    audit(db, user, "company.created", "company", company.id, company_id=company.id,
          summary=f"Created company {company.name}", request=request)
    db.commit()
    return _out(company, {})


@router.get("/{company_id}", response_model=CompanyOut)
def get_company(company_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    c = get_company_or_404(db, company_id)
    return _out(c, _counts(db, [c.id]))


@router.put("/{company_id}", response_model=CompanyOut)
def update_company(company_id: uuid.UUID, body: CompanyIn, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_role("editor"))):
    c = get_company_or_404(db, company_id)
    dup = db.scalar(select(Company).where(func.lower(Company.name) == body.name.lower(), Company.id != c.id))
    if dup:
        raise HTTPException(409, "A company with this name already exists.")
    data = body.model_dump()
    for key in ("legal_form", "rsin", "kor_enabled", "invoice_language", "bic", "account_holder", "payment_qr", "payment_qr_kind", "invoice_template",
                "reminders_enabled", "reminder_days"):
        if key not in body.model_fields_set:  # older clients don't send these: keep what is stored
            data.pop(key)
    before = {k: getattr(c, k) for k in data}
    for k, v in data.items():
        setattr(c, k, v)
    changed = {k: [before[k], v] for k, v in data.items() if before[k] != v}
    audit(db, user, "company.updated", "company", c.id, company_id=c.id, summary=f"Updated company {c.name}",
          details={"changed": changed}, request=request)
    db.commit()
    return _out(c, _counts(db, [c.id]))


@router.delete("/{company_id}")
def delete_company(company_id: uuid.UUID, request: Request, confirm_name: str = Query(...),
                   db: Session = Depends(get_db), user: User = Depends(require_role("admin"))):
    c = get_company_or_404(db, company_id)
    if confirm_name.strip() != c.name:
        raise HTTPException(400, "Type the company name exactly to confirm deletion.")
    issued = db.scalar(select(func.count(Invoice.id)).where(Invoice.company_id == c.id,
                                                            Invoice.status != "draft")) or 0
    if issued:
        raise HTTPException(409, f"This business has {issued} issued invoice(s), which you need to keep for your "
                                 "records. It can't be deleted.")
    docs = db.scalars(select(Document).where(Document.company_id == c.id)).all()
    for d in docs:
        doc_service.delete_document_files(d)
        db.delete(d)
    if c.logo_key:
        get_storage().delete(c.logo_key)
    audit(db, user, "company.deleted", "company", c.id, company_id=c.id,
          summary=f"Deleted company {c.name} and {len(docs)} document(s)", request=request)
    db.delete(c)
    db.commit()
    return {"ok": True, "deleted_documents": len(docs)}


@router.post("/{company_id}/logo", response_model=CompanyOut)
async def upload_logo(company_id: uuid.UUID, request: Request, file: UploadFile = File(...),
                      db: Session = Depends(get_db), user: User = Depends(require_role("editor"))):
    c = get_company_or_404(db, company_id)
    data = await file.read(2 * 1024 * 1024 + 1)
    if len(data) > 2 * 1024 * 1024:
        raise HTTPException(400, "Logo must be smaller than 2 MB.")
    mime = next((m for sig, m in LOGO_TYPES.items() if data.startswith(sig)), None)
    if not mime:
        raise HTTPException(400, "Logo must be a PNG, JPEG, GIF or WebP image.")
    try:
        from PIL import Image

        Image.open(io.BytesIO(data)).verify()
    except Exception:
        raise HTTPException(400, "The logo image is corrupt.")
    storage = get_storage()
    old = c.logo_key
    key = f"companies/{c.id}/logo/{uuid.uuid4().hex}"
    storage.save(key, data)
    c.logo_key, c.logo_mime = key, mime
    if old:
        storage.delete(old)
    audit(db, user, "company.logo_updated", "company", c.id, company_id=c.id, summary=f"Updated logo of {c.name}",
          request=request)
    db.commit()
    return _out(c, _counts(db, [c.id]))


@router.get("/{company_id}/logo")
def get_logo(company_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    c = get_company_or_404(db, company_id)
    if not c.logo_key:
        raise HTTPException(404, "No logo.")
    return Response(get_storage().read(c.logo_key), media_type=c.logo_mime or "image/png",
                    headers={"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"})


@router.get("/{company_id}/tree")
def company_tree(company_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Folder structure: year -> month -> {original, edited, other} counts."""
    get_company_or_404(db, company_id)
    rows = db.execute(
        select(Document.folder_year, Document.folder_month, Document.is_edited, Document.category,
               func.count(Document.id))
        .where(Document.company_id == company_id)
        .group_by(Document.folder_year, Document.folder_month, Document.is_edited, Document.category)
    ).all()
    tree: dict[int, dict[int, dict[str, int]]] = {}
    for year, month, edited, category, n in rows:
        m = tree.setdefault(year, {}).setdefault(month, {"original": 0, "edited": 0, "other": 0, "total": 0})
        if category == "other":
            m["other"] += n
        else:
            m["original"] += n  # every document keeps its original
            if edited:
                m["edited"] += n
        m["total"] += n
    return [
        {"year": y, "total": sum(mm["total"] for mm in months.values()),
         "months": [{"month": mo, **counts} for mo, counts in sorted(months.items(), reverse=True)]}
        for y, months in sorted(tree.items(), reverse=True)
    ]


@router.get("/{company_id}/download")
def download_company(
    company_id: uuid.UUID,
    request: Request,
    year: int | None = None,
    month: int | None = Query(None, ge=1, le=12),
    versions: str = Query("both", pattern="^(both|original|edited)$"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    c = get_company_or_404(db, company_id)
    stmt = select(Document).where(Document.company_id == c.id)
    if year:
        stmt = stmt.where(Document.folder_year == year)
    if month:
        stmt = stmt.where(Document.folder_month == month)
    docs = db.scalars(stmt.order_by(Document.folder_year, Document.folder_month, Document.filename)).all()
    if not docs:
        raise HTTPException(404, "No documents match this selection.")
    entries = []
    for d in docs:
        folder = f"{d.folder_year:04d}/{d.folder_month:02d}"
        orig = doc_service.original_version(d)
        if versions in ("both", "original"):
            sub = "Other Documents" if d.category == "other" else "Original PDFs"
            entries.append((f"{folder}/{sub}", doc_service.download_name(d, orig), orig))
        if versions in ("both", "edited") and d.is_edited and d.current_version and d.current_version.kind != "original":
            entries.append((f"{folder}/Edited PDFs", doc_service.download_name(d, d.current_version), d.current_version))
    if not entries:
        raise HTTPException(404, "No edited documents match this selection.")
    data = build_zip(entries)
    label = doc_service.slug(c.name) + (f"_{year}" if year else "") + (f"_{month:02d}" if month else "")
    audit(db, user, "company.downloaded", "company", c.id, company_id=c.id,
          summary=f"Downloaded {len(entries)} file(s) of {c.name}", request=request, commit=True)
    return stream_bytes(data, "application/zip", {
        "Content-Disposition": f'attachment; filename="{label}_{versions}.zip"', "Cache-Control": "private, no-store"})
