import base64
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Optional

import httpx
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.gmail.oauth import GMAIL_SEND_SCOPE, get_valid_gmail_access_token
from app.jobs.verification import check_domain_mx
from app.models.application import Application
from app.models.enums import ApplicationStatus, ContactVerificationStatus
from app.models.job import JobOpportunity
from app.models.resume import ResumeVersion
from app.resume.service import get_resume_bytes
from app.services.approval_service import _check_rate_limits_and_cooldown
from app.services.audit_service import log_audit_event
from app.services.crypto_service import compute_approval_hash

GMAIL_SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
MAX_GMAIL_ATTACHMENT_BYTES = 25 * 1024 * 1024


def build_mime_message_with_pdf(
    sender_email: str,
    recipient_email: str,
    subject: str,
    body: str,
    pdf_bytes: bytes,
    pdf_filename: str,
) -> str:
    """Build RFC 2822 MIME message with PDF attachment and return base64url string."""
    if len(pdf_bytes) > MAX_GMAIL_ATTACHMENT_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="PDF attachment exceeds Gmail 25 MB limit.",
        )

    msg = EmailMessage()
    msg["From"] = sender_email
    msg["To"] = recipient_email
    msg["Subject"] = subject
    msg.set_content(body)
    msg.add_attachment(
        pdf_bytes,
        maintype="application",
        subtype="pdf",
        filename=pdf_filename,
    )
    return base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")


def send_approved_application(
    db: Session,
    application_id: int,
    actor: str,
    idempotency_key: str,
    http_client: Optional[httpx.Client] = None,
    mx_checker=None,
) -> Application:
    """Send an explicitly approved application via Gmail API after verifying all security gates."""
    if not settings.gmail_send_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Gmail sending is currently disabled (GMAIL_SEND_ENABLED=false).",
        )

    cleaned_key = idempotency_key.strip()
    if not cleaned_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Idempotency-Key header is required before sending.",
        )

    # Idempotency check: if already sent with this key, return existing record without re-sending
    already_used = db.scalar(select(Application).where(Application.idempotency_key == cleaned_key))
    if already_used is not None:
        return already_used

    app_record = db.get(Application, application_id)
    if app_record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")

    if app_record.status != ApplicationStatus.APPROVED.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Application must be Approved before sending (current status: {app_record.status}).",
        )

    expected_hash = compute_approval_hash(
        recipient_email=app_record.recipient_email,
        email_subject=app_record.email_subject,
        email_body=app_record.email_body,
        resume_id=app_record.resume_id,
    )
    if not app_record.approval_hash or app_record.approval_hash != expected_hash:
        log_audit_event(
            db,
            actor=actor,
            action="send_blocked_hash_mismatch",
            entity_type="application",
            entity_id=str(app_record.id),
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Approval hash mismatch: email or attachment changed after approval. Re-approve before sending.",
        )

    if app_record.contact_verification_status != ContactVerificationStatus.VERIFIED.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot send to unverified or unknown recipient.",
        )

    checker = mx_checker or check_domain_mx
    if not checker(app_record.recipient_email.split("@", 1)[1]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Recipient domain MX validation failed.",
        )

    if app_record.resume_id is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Resume attachment required.")
    resume = db.get(ResumeVersion, app_record.resume_id)
    if resume is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attached resume not found.")
    pdf_bytes = get_resume_bytes(resume, db=db)

    _check_rate_limits_and_cooldown(db, app_record)

    own_client = http_client is None
    client = http_client or httpx.Client(timeout=20.0)
    try:
        access_token, token_record = get_valid_gmail_access_token(db, http_client=client)
        if GMAIL_SEND_SCOPE not in (token_record.scopes or []):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Gmail OAuth token lacks gmail.send permission. Reconnect Gmail with send scope.",
            )

        raw_mime = build_mime_message_with_pdf(
            sender_email=token_record.account_email,
            recipient_email=app_record.recipient_email,
            subject=app_record.email_subject,
            body=app_record.email_body,
            pdf_bytes=pdf_bytes,
            pdf_filename=resume.original_filename,
        )

        resp = client.post(
            GMAIL_SEND_URL,
            headers={"Authorization": f"Bearer {access_token}"},
            json={"raw": raw_mime},
        )
    finally:
        if own_client:
            client.close()

    if resp.status_code != 200 or not resp.json().get("id"):
        app_record.status = ApplicationStatus.SEND_FAILED.value
        app_record.last_error = f"Gmail API send failed ({resp.status_code}): {resp.text[:300]}"
        db.commit()
        db.refresh(app_record)
        log_audit_event(
            db,
            actor=actor,
            action="application_send_failed",
            entity_type="application",
            entity_id=str(app_record.id),
            details={"status_code": resp.status_code},
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=app_record.last_error,
        )

    gmail_resp = resp.json()
    app_record.idempotency_key = cleaned_key
    app_record.gmail_message_id = str(gmail_resp["id"])
    app_record.gmail_thread_id = gmail_resp.get("threadId")
    app_record.sent_at = datetime.now(timezone.utc)
    app_record.status = ApplicationStatus.SENT.value
    app_record.last_error = None

    job = db.get(JobOpportunity, app_record.job_id)
    if job is not None:
        job.status = ApplicationStatus.SENT.value

    db.commit()
    db.refresh(app_record)

    log_audit_event(
        db,
        actor=actor,
        action="application_sent",
        entity_type="application",
        entity_id=str(app_record.id),
        details={
            "gmail_message_id": app_record.gmail_message_id,
            "recipient": app_record.recipient_email,
            "resume_id": app_record.resume_id,
        },
    )
    return app_record
