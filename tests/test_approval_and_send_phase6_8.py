import base64
from datetime import datetime, timedelta, timezone
from email import message_from_bytes

import fitz
import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select

from conftest import TEST_PASSWORD
from app.config import settings
from app.gmail.oauth import GMAIL_READONLY_SCOPE, GMAIL_SEND_SCOPE
from app.gmail.sender import send_approved_application
from app.models.application import Application
from app.models.audit_log import AuditLog
from app.models.enums import ApplicationStatus, ContactVerificationStatus
from app.models.job import JobOpportunity
from app.models.oauth_token import OAuthToken
from app.models.profile import CandidateProfile
from app.resume.service import create_resume_version
from app.services.approval_service import (
    approve_application,
    edit_application_draft,
    mark_application_status,
)
from app.services.crypto_service import encrypt_secret


def _make_pdf(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    return doc.tobytes()


def _seed_ready_application(
    db_session,
    tmp_path,
    company: str = "FinScale Tech",
    role: str = "Java Developer",
    recipient: str = "hr@finscale.io",
    verification: ContactVerificationStatus = ContactVerificationStatus.VERIFIED,
    scopes=None,
):
    settings.storage_dir = str(tmp_path)
    resume = create_resume_version(
        db=db_session,
        actor="ankitraj727706@gmail.com",
        original_filename="Ankit_Raj_Resume.pdf",
        content=_make_pdf("Ankit Raj\nJava, Spring Boot, FastAPI, PostgreSQL"),
        version_name="Java Resume",
        category="java",
        is_default=True,
    )

    if db_session.scalar(select(OAuthToken).where(OAuthToken.provider == "gmail")) is None:
        db_session.add(
            OAuthToken(
                provider="gmail",
                account_email="ankitraj727706@gmail.com",
                encrypted_access_token=encrypt_secret("valid-access"),
                encrypted_refresh_token=encrypt_secret("valid-refresh"),
                scopes=scopes if scopes is not None else [GMAIL_READONLY_SCOPE, GMAIL_SEND_SCOPE],
                expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
            )
        )

    job = JobOpportunity(
        company_name=company,
        normalized_company=company.lower(),
        job_title=role,
        normalized_job_title=role.lower(),
        description="Java Spring Boot backend role",
        job_url="https://finscale.io/jobs/1",
        source_type="greenhouse",
        hr_email=recipient,
        contact_verification_status=verification.value,
        mx_valid=True,
        status=ApplicationStatus.PENDING_APPROVAL.value,
    )
    db_session.add(job)
    db_session.flush()

    app_record = Application(
        job_id=job.id,
        company_name=company,
        normalized_company=company.lower(),
        job_title=role,
        normalized_job_title=role.lower(),
        recipient_email=recipient,
        contact_verification_status=verification.value,
        email_subject=f"Application for {role} – Ankit Raj",
        email_body=f"Dear Hiring Team at {company}, applying for {role}.",
        resume_id=resume.id,
        status=ApplicationStatus.PENDING_APPROVAL.value,
    )
    db_session.add(app_record)
    db_session.commit()
    db_session.refresh(app_record)
    return app_record, resume


def test_unapproved_and_tampered_and_unverified_applications_cannot_send(db_session, tmp_path):
    app_record, _ = _seed_ready_application(db_session, tmp_path)

    # 1. Pending Approval cannot be sent directly
    with pytest.raises(HTTPException) as exc1:
        send_approved_application(
            db_session,
            app_record.id,
            actor="ankitraj727706@gmail.com",
            idempotency_key="key-1",
            mx_checker=lambda _d: True,
        )
    assert exc1.value.status_code == 400

    # 2. Approve locks hash, then editing clears approval_hash and resets status
    approved = approve_application(
        db_session, app_record.id, actor="ankitraj727706@gmail.com", mx_checker=lambda _d: True
    )
    assert approved.status == ApplicationStatus.APPROVED.value
    assert approved.approval_hash is not None

    edited = edit_application_draft(
        db_session,
        app_record.id,
        actor="ankitraj727706@gmail.com",
        email_body="Updated body after approval",
    )
    assert edited.status == ApplicationStatus.PENDING_APPROVAL.value
    assert edited.approval_hash is None

    # 3. Direct DB tampering after approval must be blocked by hash mismatch
    reapproved = approve_application(
        db_session, app_record.id, actor="ankitraj727706@gmail.com", mx_checker=lambda _d: True
    )
    reapproved.email_body = "Tampered body!"
    db_session.commit()

    with pytest.raises(HTTPException) as exc2:
        send_approved_application(
            db_session,
            app_record.id,
            actor="ankitraj727706@gmail.com",
            idempotency_key="key-2",
            mx_checker=lambda _d: True,
        )
    assert exc2.value.status_code == 409
    assert db_session.scalar(select(AuditLog).where(AuditLog.action == "send_blocked_hash_mismatch")) is not None

    # 4. Unverified contact cannot be approved
    unverified_app, _ = _seed_ready_application(
        db_session,
        tmp_path,
        company="Agency Ltd",
        role="Backend Dev",
        recipient="someone@agency.com",
        verification=ContactVerificationStatus.PUBLIC_UNVERIFIED,
    )
    with pytest.raises(HTTPException) as exc3:
        approve_application(
            db_session, unverified_app.id, actor="ankitraj727706@gmail.com", mx_checker=lambda _d: True
        )
    assert exc3.value.status_code == 400


def test_approve_and_send_attaches_pdf_enforces_idempotency_and_records_gmail_id(db_session, tmp_path):
    app_record, _ = _seed_ready_application(db_session, tmp_path)
    approved = approve_application(
        db_session, app_record.id, actor="ankitraj727706@gmail.com", mx_checker=lambda _d: True
    )

    captured_requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request.read())
        return httpx.Response(200, json={"id": "gmail-sent-777", "threadId": "thread-777"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as mock_client:
        sent = send_approved_application(
            db_session,
            approved.id,
            actor="ankitraj727706@gmail.com",
            idempotency_key="idem-send-1",
            http_client=mock_client,
            mx_checker=lambda _d: True,
        )
        # Re-sending with same Idempotency-Key returns same record without hitting Gmail again
        duplicate_click = send_approved_application(
            db_session,
            approved.id,
            actor="ankitraj727706@gmail.com",
            idempotency_key="idem-send-1",
            http_client=mock_client,
            mx_checker=lambda _d: True,
        )

    assert len(captured_requests) == 1
    assert sent.status == ApplicationStatus.SENT.value
    assert sent.gmail_message_id == "gmail-sent-777"
    assert duplicate_click.gmail_message_id == "gmail-sent-777"

    # Verify MIME payload contains actual PDF bytes
    import json
    raw_b64 = json.loads(captured_requests[0].decode("utf-8"))["raw"]
    mime_msg = message_from_bytes(base64.urlsafe_b64decode(raw_b64))
    assert mime_msg["To"] == "hr@finscale.io"
    attachments = [
        part for part in mime_msg.walk() if part.get_content_type() == "application/pdf"
    ]
    assert len(attachments) == 1
    assert attachments[0].get_filename() == "Ankit_Raj_Resume.pdf"
    assert attachments[0].get_payload(decode=True).startswith(b"%PDF-")


def test_company_cooldown_daily_limit_and_send_failure_handling(db_session, tmp_path):
    app1, _ = _seed_ready_application(
        db_session, tmp_path, company="CoolCorp", role="Java Dev", recipient="hr@coolcorp.io"
    )
    app1 = approve_application(
        db_session, app1.id, actor="ankitraj727706@gmail.com", mx_checker=lambda _d: True
    )

    def ok_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "msg-cool-1", "threadId": "thr-cool-1"})

    with httpx.Client(transport=httpx.MockTransport(ok_handler)) as mock_client:
        send_approved_application(
            db_session,
            app1.id,
            actor="ankitraj727706@gmail.com",
            idempotency_key="cool-1",
            http_client=mock_client,
            mx_checker=lambda _d: True,
        )

    # Same company within 30-day cooldown must be blocked
    app2, _ = _seed_ready_application(
        db_session, tmp_path, company="CoolCorp", role="Python Dev", recipient="hr@coolcorp.io"
    )
    with pytest.raises(HTTPException) as cooldown_exc:
        approve_application(
            db_session, app2.id, actor="ankitraj727706@gmail.com", mx_checker=lambda _d: True
        )
    assert cooldown_exc.value.status_code == 409

    # Daily limit check (set limit to 1 so second company is blocked)
    profile = db_session.scalar(select(CandidateProfile).limit(1))
    profile.daily_send_limit = 1
    db_session.commit()

    app3, _ = _seed_ready_application(
        db_session, tmp_path, company="OtherCorp", role="Backend Dev", recipient="hr@othercorp.io"
    )
    with pytest.raises(HTTPException) as limit_exc:
        approve_application(
            db_session, app3.id, actor="ankitraj727706@gmail.com", mx_checker=lambda _d: True
        )
    assert limit_exc.value.status_code == 429

    # Restore limit and verify Gmail 500 failure marks Send Failed (never Sent)
    profile.daily_send_limit = 10
    db_session.commit()
    app3 = approve_application(
        db_session, app3.id, actor="ankitraj727706@gmail.com", mx_checker=lambda _d: True
    )

    def fail_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="Upstream Gmail Error")

    with httpx.Client(transport=httpx.MockTransport(fail_handler)) as fail_client:
        with pytest.raises(HTTPException) as fail_exc:
            send_approved_application(
                db_session,
                app3.id,
                actor="ankitraj727706@gmail.com",
                idempotency_key="fail-1",
                http_client=fail_client,
                mx_checker=lambda _d: True,
            )
    assert fail_exc.value.status_code == 502
    db_session.refresh(app3)
    assert app3.status == ApplicationStatus.SEND_FAILED.value
    assert app3.gmail_message_id is None


def test_reject_and_save_for_later_api_endpoints(client, db_session, tmp_path):
    res = client.post(
        "/api/auth/login",
        json={"email": "ankitraj727706@gmail.com", "password": TEST_PASSWORD},
    )
    assert res.status_code == 200

    app_record, _ = _seed_ready_application(db_session, tmp_path)

    saved = client.post(f"/api/applications/{app_record.id}/save-for-later")
    assert saved.status_code == 200
    assert saved.json()["status"] == ApplicationStatus.SAVED_FOR_LATER.value

    rejected = client.post(f"/api/applications/{app_record.id}/reject")
    assert rejected.status_code == 200
    assert rejected.json()["status"] == ApplicationStatus.SKIPPED.value
