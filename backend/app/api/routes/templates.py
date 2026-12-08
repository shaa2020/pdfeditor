import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, require_role
from app.models import EditingRule, RuleTemplate, User
from app.schemas import TemplateIn, TemplateOut
from app.services.audit import audit

router = APIRouter(prefix="/api/rule-templates", tags=["rule templates"])


def _rules(body: TemplateIn) -> list[EditingRule]:
    return [EditingRule(find=r.find, replace=r.replace, case_sensitive=r.case_sensitive, whole_word=r.whole_word,
                        enabled=r.enabled, scope="all", document_ids=[], position=i) for i, r in enumerate(body.rules)]


@router.get("", response_model=list[TemplateOut])
def list_templates(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return db.scalars(select(RuleTemplate).order_by(RuleTemplate.name)).all()


@router.post("", response_model=TemplateOut, status_code=201)
def create_template(body: TemplateIn, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_role("editor"))):
    if not body.rules:
        raise HTTPException(400, "A template needs at least one rule.")
    tpl = RuleTemplate(name=body.name, description=body.description, created_by_id=user.id, rules=_rules(body))
    db.add(tpl)
    db.flush()
    audit(db, user, "template.created", "rule_template", tpl.id, summary=f"Created rule template '{tpl.name}'",
          request=request)
    db.commit()
    return tpl


@router.put("/{template_id}", response_model=TemplateOut)
def update_template(template_id: uuid.UUID, body: TemplateIn, db: Session = Depends(get_db),
                    _: User = Depends(require_role("editor"))):
    tpl = db.get(RuleTemplate, template_id)
    if not tpl:
        raise HTTPException(404, "Template not found.")
    tpl.name, tpl.description = body.name, body.description
    tpl.rules.clear()
    db.flush()
    tpl.rules.extend(_rules(body))
    db.commit()
    db.refresh(tpl)
    return tpl


@router.delete("/{template_id}")
def delete_template(template_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_role("editor"))):
    tpl = db.get(RuleTemplate, template_id)
    if not tpl:
        raise HTTPException(404, "Template not found.")
    audit(db, user, "template.deleted", "rule_template", tpl.id, summary=f"Deleted rule template '{tpl.name}'",
          request=request)
    db.delete(tpl)
    db.commit()
    return {"ok": True}
