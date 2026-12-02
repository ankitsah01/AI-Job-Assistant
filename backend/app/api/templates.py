from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.email_template import EmailTemplate
from app.schemas.common import EmailTemplateResponse
from app.services.auth_service import get_current_owner

router = APIRouter(prefix="/api/templates", tags=["templates"])


class TemplateUpsertRequest(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    category: str = Field(default="general", max_length=100)
    subject_template: str = Field(min_length=1, max_length=500)
    body_template: str = Field(min_length=1)
    is_default: bool = False


@router.get("", response_model=List[EmailTemplateResponse])
def list_templates(
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    return db.scalars(select(EmailTemplate).order_by(EmailTemplate.id.asc())).all()


@router.post("", response_model=EmailTemplateResponse)
def create_template(
    payload: TemplateUpsertRequest,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    if payload.is_default:
        for existing in db.scalars(select(EmailTemplate).where(EmailTemplate.is_default.is_(True))).all():
            existing.is_default = False
    tpl = EmailTemplate(**payload.model_dump())
    db.add(tpl)
    db.commit()
    db.refresh(tpl)
    return tpl


@router.put("/{template_id}", response_model=EmailTemplateResponse)
def update_template(
    template_id: int,
    payload: TemplateUpsertRequest,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    tpl = db.get(EmailTemplate, template_id)
    if tpl is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found.")
    if payload.is_default:
        for existing in db.scalars(select(EmailTemplate).where(EmailTemplate.is_default.is_(True))).all():
            existing.is_default = False
    tpl.name = payload.name
    tpl.category = payload.category
    tpl.subject_template = payload.subject_template
    tpl.body_template = payload.body_template
    tpl.is_default = payload.is_default
    db.commit()
    db.refresh(tpl)
    return tpl
