from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.application import Application
from app.models.pdf_lead import PdfLeadBatch, PdfLeadItem
from app.services.auth_service import get_current_owner
from app.services.pdf_lead_service import process_lead_pdf, send_batch_pending_applications

router = APIRouter(prefix="/api/leads", tags=["leads"])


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
                "job_title": item.job_title,
                "additional_instructions": item.additional_instructions,
                "job_id": item.job_id,
                "application_id": item.application_id,
                "outcome": item.outcome,
                "detail": item.detail,
                "email_subject": app_record.email_subject if app_record else None,
                "email_body": app_record.email_body if app_record else None,
                "application_status": app_record.status if app_record else None,
                "created_at": item.created_at,
            }
        )

    return {
        "id": batch.id,
        "filename": batch.filename,
        "mode": batch.mode,
        "resume_id": batch.resume_id,
        "total_extracted": batch.total_extracted,
        "drafts_created": batch.drafts_created,
        "sent_count": batch.sent_count,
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


@router.post("/batches/{batch_id}/send-all")
def send_all_batch_drafts(
    batch_id: int,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    batch = send_batch_pending_applications(db=db, batch_id=batch_id, actor=current_owner)
    return _serialize_batch(db, batch)
