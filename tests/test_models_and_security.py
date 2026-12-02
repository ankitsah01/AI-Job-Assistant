import pytest
from sqlalchemy.exc import IntegrityError

from app.models.application import Application
from app.models.job import JobOpportunity
from app.services.crypto_service import compute_approval_hash, decrypt_secret, encrypt_secret


def test_fernet_token_encryption_roundtrip():
    raw = "test-only-oauth-refresh-token"
    encrypted = encrypt_secret(raw)
    assert encrypted != raw
    assert decrypt_secret(encrypted) == raw


def test_approval_hash_detects_tampering():
    original = compute_approval_hash(
        recipient_email="hr@example.com",
        email_subject="Application for Backend Developer",
        email_body="Hello team",
        resume_id=1,
    )
    edited_body = compute_approval_hash(
        recipient_email="hr@example.com",
        email_subject="Application for Backend Developer",
        email_body="Hello team - modified",
        resume_id=1,
    )
    changed_resume = compute_approval_hash(
        recipient_email="hr@example.com",
        email_subject="Application for Backend Developer",
        email_body="Hello team",
        resume_id=2,
    )
    assert original != edited_body
    assert original != changed_resume


def test_duplicate_job_and_application_constraints(db_session):
    job1 = JobOpportunity(
        company_name="Acme Corp",
        normalized_company="acme corp",
        job_title="Backend Developer",
        normalized_job_title="backend developer",
        description="Test-only fixture",
        job_url="https://example.com/jobs/1",
        source_type="test_fixture",
    )
    db_session.add(job1)
    db_session.commit()

    duplicate_job = JobOpportunity(
        company_name="Acme Corp",
        normalized_company="acme corp",
        job_title="Backend Developer",
        normalized_job_title="backend developer",
        description="Test-only duplicate",
        job_url="https://example.com/jobs/2",
        source_type="test_fixture",
    )
    db_session.add(duplicate_job)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    app1 = Application(
        job_id=job1.id,
        company_name="Acme Corp",
        normalized_company="acme corp",
        job_title="Backend Developer",
        normalized_job_title="backend developer",
        recipient_email="hr@acme.example",
        email_subject="Test-only subject",
        email_body="Test-only body",
    )
    db_session.add(app1)
    db_session.commit()

    job2 = JobOpportunity(
        company_name="Acme Corp",
        normalized_company="acme corp",
        job_title="Java Developer",
        normalized_job_title="java developer",
        description="Test-only second role",
        job_url="https://example.com/jobs/3",
        source_type="test_fixture",
    )
    db_session.add(job2)
    db_session.commit()

    duplicate_app = Application(
        job_id=job2.id,
        company_name="Acme Corp",
        normalized_company="acme corp",
        job_title="Backend Developer",
        normalized_job_title="backend developer",
        recipient_email="hr@acme.example",
        email_subject="Test-only duplicate",
        email_body="Test-only duplicate",
    )
    db_session.add(duplicate_app)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()
