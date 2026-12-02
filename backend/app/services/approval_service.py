from datetime import datetime, time, timedelta, timezone
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.jobs.verification import check_domain_mx
from app.models.application import Application
from app.models.enums import ApplicationStatus, ContactVerificationStatus
from app.models.job import JobOpportunity
from app.models.profile import CandidateProfile
from app.models.resume import ResumeVersion
from app.resume.service import get_resume_bytes
from app.services.audit_service import log_audit_event
from app.services.crypto_service import compute_approval_hash

SENT_ACTIVE_STATUSES = {
    ApplicationStatus.SENT.value,
    ApplicationStatus.REPLIED.value,
    ApplicationStatus.INTERVIEW_SCHEDULED.value,
    ApplicationStatus.REJECTED.value,
    ApplicationStatus.NO_RESPONSE.value,
}


def _check_rate_limits_and_cooldown(db: Session, application: Application) -> None:
    profile = db.scalar(select(CandidateProfile).limit(1))
    daily_limit = profile.daily_send_limit if profile else settings.daily_send_limit
    cooldown_days = profile.company_cooldown_days if profile else settings.company_cooldown_days

    today_start = datetime.combine(datetime.now(timezone.utc).date(), time.min, tzinfo=timezone.utc)
    sent_today = (
        db.scalar(
            select(func.count(Application.id)).where(
                Application.sent_at.is_not(None),
                Application.sent_at >= today_start,
            )
        )
        or 0
    )
    if sent_today >= daily_limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Daily send limit reached ({sent_today}/{daily_limit}). Try again tomorrow.",
        )

    cooldown_cutoff = datetime.now(timezone.utc) - timedelta(days=cooldown_days)
    recent_company_app = db.scalar(
        select(Application).where(
            Application.id != application.id,
            Application.normalized_company == application.normalized_company,
            Application.status.in_(SENT_ACTIVE_STATUSES),
            Application.sent_at.is_not(None),
            Application.sent_at >= cooldown_cutoff,
        )
    )
    if recent_company_app is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Company cooldown active: already applied to '{application.company_name}' "
                f"within the last {cooldown_days} days."
            ),
        )


def edit_application_draft(
    db: Session,
    application_id: int,
    actor: str,
    recipient_email: Optional[str] = None,
    email_subject: Optional[str] = None,
    email_body: Optional[str] = None,
    resume_id: Optional[int] = None,
) -> Application:
    app_record = db.get(Application, application_id)
    if app_record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")

    if app_record.status in SENT_ACTIVE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot edit an application that has already been sent.",
        )

    if recipient_email is not None:
        cleaned_email = recipient_email.strip().lower()
        app_record.recipient_email = cleaned_email
        # Manually changing recipient requires re-verification unless it matches verified job HR email
        job = db.get(JobOpportunity, app_record.job_id)
        if job and job.hr_email and job.hr_email.lower() == cleaned_email:
            app_record.contact_verification_status = job.contact_verification_status
        else:
            app_record.contact_verification_status = ContactVerificationStatus.PUBLIC_UNVERIFIED.value

    if email_subject is not None:
        app_record.email_subject = email_subject.strip()
    if email_body is not None:
        app_record.email_body = email_body.strip()
    if resume_id is not None:
        resume = db.get(ResumeVersion, resume_id)
        if resume is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume version not found.")
        app_record.resume_id = resume.id

    # Tamper-proof invariant: any edit invalidates prior approval hash
    app_record.approval_hash = None
    app_record.approved_at = None
    app_record.status = ApplicationStatus.PENDING_APPROVAL.value

    db.commit()
    db.refresh(app_record)

    log_audit_event(
        db,
        actor=actor,
        action="application_edited",
        entity_type="application",
        entity_id=str(app_record.id),
    )
    return app_record


def approve_application(
    db: Session,
    application_id: int,
    actor: str,
    mx_checker=None,
) -> Application:
    app_record = db.get(Application, application_id)
    if app_record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")

    if app_record.status in SENT_ACTIVE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Application has already been sent.",
        )

    if app_record.contact_verification_status != ContactVerificationStatus.VERIFIED.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Recipient '{app_record.recipient_email}' is '{app_record.contact_verification_status}'. "
                "Only Verified contacts can be approved for automated sending."
            ),
        )

    checker = mx_checker or check_domain_mx
    if "@" not in app_record.recipient_email or not checker(app_record.recipient_email.split("@", 1)[1]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Recipient domain failed MX record validation.",
        )

    if app_record.resume_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A PDF resume attachment must be selected before approving.",
        )

    resume = db.get(ResumeVersion, app_record.resume_id)
    if resume is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attached resume not found.")
    get_resume_bytes(resume, db=db)  # Verifies PDF exists on disk or in DB

    _check_rate_limits_and_cooldown(db, app_record)

    approval_hash = compute_approval_hash(
        recipient_email=app_record.recipient_email,
        email_subject=app_record.email_subject,
        email_body=app_record.email_body,
        resume_id=app_record.resume_id,
    )
    app_record.approval_hash = approval_hash
    app_record.approved_at = datetime.now(timezone.utc)
    app_record.status = ApplicationStatus.APPROVED.value

    job = db.get(JobOpportunity, app_record.job_id)
    if job is not None:
        job.status = ApplicationStatus.APPROVED.value

    db.commit()
    db.refresh(app_record)

    log_audit_event(
        db,
        actor=actor,
        action="application_approved",
        entity_type="application",
        entity_id=str(app_record.id),
        details={"approval_hash": approval_hash},
    )
    return app_record


def mark_application_status(
    db: Session,
    application_id: int,
    new_status: ApplicationStatus,
    actor: str,
) -> Application:
    app_record = db.get(Application, application_id)
    if app_record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")

    if new_status in {ApplicationStatus.APPROVED, ApplicationStatus.SENT}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Use the dedicated approve/send endpoints for Approved or Sent transitions.",
        )

    app_record.status = new_status.value
    if new_status in {
        ApplicationStatus.SAVED_FOR_LATER,
        ApplicationStatus.SKIPPED,
        ApplicationStatus.PENDING_APPROVAL,
    }:
        app_record.approval_hash = None
        app_record.approved_at = None

    job = db.get(JobOpportunity, app_record.job_id)
    if job is not None:
        job.status = new_status.value

    db.commit()
    db.refresh(app_record)

    log_audit_event(
        db,
        actor=actor,
        action="application_status_changed",
        entity_type="application",
        entity_id=str(app_record.id),
        details={"status": new_status.value},
    )
    return app_record
