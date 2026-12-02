from typing import Optional
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database.session import get_db
from app.gmail.sender import send_approved_application
from app.models.application import Application
from app.models.enums import ApplicationStatus
from app.models.job import JobOpportunity
from app.models.resume import ResumeVersion
from app.services.approval_service import (
    approve_application,
    edit_application_draft,
    mark_application_status,
)
from app.services.auth_service import get_current_owner

router = APIRouter(prefix="/api/applications", tags=["applications"])


class ApplicationEditRequest(BaseModel):
    recipient_email: Optional[EmailStr] = None
    email_subject: Optional[str] = Field(default=None, min_length=1, max_length=500)
    email_body: Optional[str] = Field(default=None, min_length=1)
    resume_id: Optional[int] = None


class TrackerStatusUpdateRequest(BaseModel):
    status: ApplicationStatus


def _serialize_application(app_record: Application, db: Session) -> dict:
    job = db.get(JobOpportunity, app_record.job_id)
    resume = db.get(ResumeVersion, app_record.resume_id) if app_record.resume_id else None
    return {
        "id": app_record.id,
        "job_id": app_record.job_id,
        "company_name": app_record.company_name,
        "job_title": app_record.job_title,
        "recipient_email": app_record.recipient_email,
        "contact_verification_status": app_record.contact_verification_status,
        "email_subject": app_record.email_subject,
        "email_body": app_record.email_body,
        "resume_id": app_record.resume_id,
        "resume_version_name": resume.version_name if resume else None,
        "resume_filename": resume.original_filename if resume else None,
        "status": app_record.status,
        "approval_hash": app_record.approval_hash,
        "approved_at": app_record.approved_at,
        "gmail_message_id": app_record.gmail_message_id,
        "gmail_thread_id": app_record.gmail_thread_id,
        "sent_at": app_record.sent_at,
        "last_error": app_record.last_error,
        "job_description": job.description if job else "",
        "job_url": job.job_url if job else "",
        "relevance_score": job.relevance_score if job else None,
        "created_at": app_record.created_at,
        "updated_at": app_record.updated_at,
    }


@router.get("")
def list_applications(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    stmt = select(Application).order_by(Application.updated_at.desc())
    if status_filter and status_filter != "all":
        stmt = stmt.where(Application.status == status_filter)
    apps = db.scalars(stmt).all()
    items = [_serialize_application(a, db) for a in apps]
    return {"items": items, "total": len(items)}


@router.patch("/{application_id}")
def edit_application(
    application_id: int,
    payload: ApplicationEditRequest,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    updated = edit_application_draft(
        db=db,
        application_id=application_id,
        actor=current_owner,
        recipient_email=str(payload.recipient_email) if payload.recipient_email else None,
        email_subject=payload.email_subject,
        email_body=payload.email_body,
        resume_id=payload.resume_id,
    )
    return _serialize_application(updated, db)


@router.post("/{application_id}/approve")
def approve_only(
    application_id: int,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    approved = approve_application(db=db, application_id=application_id, actor=current_owner)
    return _serialize_application(approved, db)


@router.post("/{application_id}/send")
def send_approved(
    application_id: int,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    sent = send_approved_application(
        db=db,
        application_id=application_id,
        actor=current_owner,
        idempotency_key=idempotency_key,
    )
    return _serialize_application(sent, db)


@router.post("/{application_id}/approve-and-send")
def approve_and_send(
    application_id: int,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    """Explicit user click: Approve (hash-locked) & Send via Gmail with PDF attachment."""
    approved = approve_application(db=db, application_id=application_id, actor=current_owner)
    if not settings.gmail_send_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Application approved, but GMAIL_SEND_ENABLED is false.",
        )
    key = (idempotency_key or "").strip() or f"app-{application_id}-{uuid.uuid4().hex}"
    sent = send_approved_application(
        db=db,
        application_id=approved.id,
        actor=current_owner,
        idempotency_key=key,
    )
    return _serialize_application(sent, db)


@router.post("/{application_id}/save-for-later")
def save_for_later(
    application_id: int,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    updated = mark_application_status(
        db=db,
        application_id=application_id,
        new_status=ApplicationStatus.SAVED_FOR_LATER,
        actor=current_owner,
    )
    return _serialize_application(updated, db)


@router.post("/{application_id}/reject")
def reject_draft(
    application_id: int,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    """User rejects/skips this draft (records Skipped so company rejection stays distinct)."""
    updated = mark_application_status(
        db=db,
        application_id=application_id,
        new_status=ApplicationStatus.SKIPPED,
        actor=current_owner,
    )
    return _serialize_application(updated, db)


@router.post("/{application_id}/status")
def update_tracker_status(
    application_id: int,
    payload: TrackerStatusUpdateRequest,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    updated = mark_application_status(
        db=db,
        application_id=application_id,
        new_status=payload.status,
        actor=current_owner,
    )
    return _serialize_application(updated, db)
