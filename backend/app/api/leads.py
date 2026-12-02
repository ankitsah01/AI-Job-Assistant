from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.base import ExtractedPdfLead
from app.database.session import get_db
from app.models.application import Application
from app.models.pdf_lead import PdfLeadBatch, PdfLeadItem
from app.services.auth_service import get_current_owner
from app.services.pdf_lead_service import (
    process_lead_pdf,
    process_manual_leads,
    send_batch_pending_applications,
    send_single_lead_item,
    skip_single_lead_item,
)

router = APIRouter(prefix="/api/leads", tags=["leads"])


class ManualLeadInput(BaseModel):
    company_name: str = Field(min_length=1, max_length=200)
    recruiter_name: Optional[str] = Field(default=None, max_length=200)
    hr_email: str = Field(min_length=3, max_length=255)
    job_title: str = Field(min_length=1, max_length=200)
    job_description: str = Field(default="")
    additional_instructions: Optional[str] = Field(default=None)


class ManualLeadBatchRequest(BaseModel):
    leads: List[ManualLeadInput] = Field(min_length=1, max_length=50)
    auto_send: bool = False
    resume_id: Optional[int] = None


def _serialize_batch(db: Session, batch: PdfLeadBatch) -> dict:
    items = db.scalars(
        select(PdfLeadItem).where(PdfLeadItem.batch_id == batch.id).order_by(PdfLeadItem.id.asc())
    ).all()
    serialized_items = []
    for item in items:
        app_record = db.get(Application, item.application_id) if item.application_id else None
        serialized_items.append(
            {
                "id": item.id,
                "batch_id": item.batch_id,
                "company_name": item.company_name,
                "recruiter_name": item.recruiter_name,
                "hr_email": item.hr_email,
                "apply_url": item.apply_url,
                "job_title": item.job_title,
                "job_description": item.job_description,
                "additional_instructions": item.additional_instructions,
                "job_id": item.job_id,
                "application_id": item.application_id,
                "relevance_score": item.relevance_score,
                "matched_skills": item.matched_skills or [],
                "missing_skills": item.missing_skills or [],
                "eligibility_status": item.eligibility_status,
                "eligibility_reason": item.eligibility_reason,
                "outcome": item.outcome,
                "detail": item.detail,
                "email_subject": app_record.email_subject if app_record else None,
                "email_body": app_record.email_body if app_record else None,
                "application_status": app_record.status if app_record else None,
                "created_at": item.created_at,
            }
        )

    portal_count = sum(1 for item in items if item.outcome == "apply_via_url")
    return {
        "id": batch.id,
        "filename": batch.filename,
        "mode": batch.mode,
        "resume_id": batch.resume_id,
        "total_extracted": batch.total_extracted,
        "drafts_created": batch.drafts_created,
        "sent_count": batch.sent_count,
        "portal_count": portal_count,
        "failed_count": batch.failed_count,
        "skipped_count": batch.skipped_count,
        "status": batch.status,
        "created_at": batch.created_at,
        "items": serialized_items,
    }


@router.get("/batches")
def list_lead_batches(
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    batches = db.scalars(select(PdfLeadBatch).order_by(PdfLeadBatch.created_at.desc()).limit(20)).all()
    return {"items": [_serialize_batch(db, b) for b in batches], "total": len(batches)}


@router.post("/upload-pdf")
async def upload_lead_pdf(
    file: UploadFile = File(...),
    auto_send: bool = Form(default=False),
    resume_id: Optional[int] = Form(default=None),
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    content = await file.read()
    batch = await process_lead_pdf(
        db=db,
        filename=file.filename or "leads.pdf",
        content=content,
        actor=current_owner,
        auto_send=auto_send,
        resume_id=resume_id,
    )
    return _serialize_batch(db, batch)


@router.post("/submit-manual")
async def submit_manual_leads(
    payload: ManualLeadBatchRequest,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    extracted = [ExtractedPdfLead(**item.model_dump()) for item in payload.leads]
    batch = await process_manual_leads(
        db=db,
        leads=extracted,
        actor=current_owner,
        auto_send=payload.auto_send,
        resume_id=payload.resume_id,
    )
    return _serialize_batch(db, batch)


@router.post("/items/{item_id}/send")
def send_single_lead(
    item_id: int,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    batch = send_single_lead_item(db=db, item_id=item_id, actor=current_owner)
    return _serialize_batch(db, batch)


@router.post("/items/{item_id}/skip")
def skip_single_lead(
    item_id: int,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    batch = skip_single_lead_item(db=db, item_id=item_id, actor=current_owner)
    return _serialize_batch(db, batch)


@router.post("/batches/{batch_id}/send-all")
def send_all_batch_drafts(
    batch_id: int,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    batch = send_batch_pending_applications(db=db, batch_id=batch_id, actor=current_owner)
    return _serialize_batch(db, batch)
