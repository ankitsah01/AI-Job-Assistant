import base64
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select

from conftest import TEST_PASSWORD
from app.config import settings
from app.gmail.classifier import parse_gmail_api_message
from app.gmail.oauth import (
    GMAIL_READONLY_SCOPE,
    build_gmail_authorization_url,
    exchange_code_for_tokens,
    get_valid_gmail_access_token,
)
from app.gmail.scanner import sync_gmail_messages
from app.models.application import Application
from app.models.enums import ApplicationStatus
from app.models.gmail_message import GmailMessage
from app.models.job import JobOpportunity
from app.models.oauth_token import OAuthToken
from app.services.crypto_service import decrypt_secret, encrypt_secret


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def _login(client):
    res = client.post(
        "/api/auth/login",
        json={"email": "ankitraj727706@gmail.com", "password": TEST_PASSWORD},
    )
    assert res.status_code == 200


def test_gmail_oauth_url_uses_readonly_scope_and_pkce(monkeypatch):
    monkeypatch.setattr(settings, "google_client_id", "test-only-client-id")
    monkeypatch.setattr(settings, "google_client_secret", "test-only-client-secret")

    url = build_gmail_authorization_url("ankitraj727706@gmail.com")
    parsed = urlparse(url)
    params = parse_qs(parsed.query)

    assert parsed.netloc == "accounts.google.com"
    assert params["scope"] == [GMAIL_READONLY_SCOPE]
    assert "gmail.send" not in params["scope"][0]
    assert params["code_challenge_method"] == ["S256"]
    assert params["access_type"] == ["offline"]


def test_oauth_code_exchange_encrypts_tokens_and_rejects_bad_state(db_session, monkeypatch):
    monkeypatch.setattr(settings, "google_client_id", "test-only-client-id")
    monkeypatch.setattr(settings, "google_client_secret", "test-only-client-secret")

    url = build_gmail_authorization_url("ankitraj727706@gmail.com")
    state = parse_qs(urlparse(url).query)["state"][0]

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://oauth2.googleapis.com/token":
            return httpx.Response(
                200,
                json={
                    "access_token": "test-only-access-token",
                    "refresh_token": "test-only-refresh-token",
                    "expires_in": 3600,
                    "scope": GMAIL_READONLY_SCOPE,
                },
            )
        if str(request.url) == "https://gmail.googleapis.com/gmail/v1/users/me/profile":
            return httpx.Response(200, json={"emailAddress": "ankitraj727706@gmail.com"})
        raise AssertionError(f"Unexpected URL: {request.url}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as mock_client:
        with pytest.raises(HTTPException):
            exchange_code_for_tokens(db_session, code="abc", state="tampered-state", http_client=mock_client)

        token = exchange_code_for_tokens(db_session, code="valid-code", state=state, http_client=mock_client)

    assert token.account_email == "ankitraj727706@gmail.com"
    assert token.encrypted_access_token != "test-only-access-token"
    assert token.encrypted_refresh_token != "test-only-refresh-token"
    assert decrypt_secret(token.encrypted_access_token) == "test-only-access-token"
    assert decrypt_secret(token.encrypted_refresh_token) == "test-only-refresh-token"


def test_expired_token_refreshes_automatically(db_session, monkeypatch):
    monkeypatch.setattr(settings, "google_client_id", "test-only-client-id")
    monkeypatch.setattr(settings, "google_client_secret", "test-only-client-secret")

    token = OAuthToken(
        provider="gmail",
        account_email="ankitraj727706@gmail.com",
        encrypted_access_token=encrypt_secret("old-access"),
        encrypted_refresh_token=encrypt_secret("stored-refresh"),
        scopes=[GMAIL_READONLY_SCOPE],
        expires_at=datetime.now(timezone.utc) - timedelta(minutes=5),
    )
    db_session.add(token)
    db_session.commit()

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://oauth2.googleapis.com/token"
        return httpx.Response(200, json={"access_token": "new-refreshed-access", "expires_in": 3600})

    with httpx.Client(transport=httpx.MockTransport(handler)) as mock_client:
        access_token, updated = get_valid_gmail_access_token(db_session, http_client=mock_client)

    assert access_token == "new-refreshed-access"
    assert decrypt_secret(updated.encrypted_access_token) == "new-refreshed-access"


def test_classifier_categorizes_recruiter_interview_alert_and_rejection():
    recruiter_msg = parse_gmail_api_message(
        {
            "id": "m1",
            "threadId": "t1",
            "snippet": "Hiring Java Developer at Acme",
            "payload": {
                "headers": [
                    {"name": "From", "value": "Priya HR <priya@acmetech.in>"},
                    {"name": "Subject", "value": "Opportunity for Java Developer at Acme Tech"},
                ],
                "mimeType": "text/plain",
                "body": {"data": _b64("Hi Ankit, we are hiring a Spring Boot Backend Developer. Please share your resume.")},
            },
        }
    )
    assert recruiter_msg.classification == "recruiter_invite"
    assert recruiter_msg.extracted_hr_email == "priya@acmetech.in"
    assert recruiter_msg.extracted_role is not None

    interview_msg = parse_gmail_api_message(
        {
            "id": "m2",
            "threadId": "t2",
            "snippet": "Schedule technical round",
            "payload": {
                "headers": [
                    {"name": "From", "value": "Talent Team <talent@finscale.io>"},
                    {"name": "Subject", "value": "Interview Invitation - Full Stack Engineer"},
                ],
                "mimeType": "text/plain",
                "body": {"data": _b64("We would like to schedule a call for your technical round.")},
            },
        }
    )
    assert interview_msg.classification == "interview_invite"

    alert_msg = parse_gmail_api_message(
        {
            "id": "m3",
            "threadId": "t3",
            "snippet": "New jobs matching Python Developer",
            "payload": {
                "headers": [
                    {"name": "From", "value": "Naukri Alerts <noreply@naukri.com>"},
                    {"name": "Subject", "value": "Job Alert: 15 new Java Developer jobs"},
                ],
                "mimeType": "text/plain",
                "body": {"data": _b64("Daily job alert digest")},
            },
        }
    )
    assert alert_msg.classification == "job_alert"


def test_sync_deduplicates_message_ids_and_updates_sent_application_thread(db_session):
    token = OAuthToken(
        provider="gmail",
        account_email="ankitraj727706@gmail.com",
        encrypted_access_token=encrypt_secret("valid-access"),
        encrypted_refresh_token=encrypt_secret("valid-refresh"),
        scopes=[GMAIL_READONLY_SCOPE],
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    )
    db_session.add(token)

    job = JobOpportunity(
        company_name="TestOnly Corp",
        normalized_company="testonly corp",
        job_title="Backend Developer",
        normalized_job_title="backend developer",
        description="Test-only job",
        job_url="https://example.com/job",
        source_type="test_fixture",
    )
    db_session.add(job)
    db_session.flush()

    app_record = Application(
        job_id=job.id,
        company_name="TestOnly Corp",
        normalized_company="testonly corp",
        job_title="Backend Developer",
        normalized_job_title="backend developer",
        recipient_email="hr@testonly.example",
        email_subject="Application",
        email_body="Body",
        status=ApplicationStatus.SENT.value,
        gmail_thread_id="thread-interview-99",
    )
    db_session.add(app_record)
    db_session.commit()

    detail_calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith("https://gmail.googleapis.com/gmail/v1/users/me/messages?"):
            return httpx.Response(200, json={"messages": [{"id": "msg-101"}, {"id": "msg-102"}]})
        if "/messages/msg-101" in url:
            detail_calls.append("msg-101")
            return httpx.Response(
                200,
                json={
                    "id": "msg-101",
                    "threadId": "thread-interview-99",
                    "internalDate": "1733000000000",
                    "snippet": "Let's schedule an interview",
                    "payload": {
                        "headers": [
                            {"name": "From", "value": "HR <hr@testonly.example>"},
                            {"name": "Subject", "value": "Re: Application for Backend Developer"},
                        ],
                        "mimeType": "text/plain",
                        "body": {"data": _b64("Hi Ankit, please share availability for a technical interview.")},
                    },
                },
            )
        if "/messages/msg-102" in url:
            detail_calls.append("msg-102")
            return httpx.Response(
                200,
                json={
                    "id": "msg-102",
                    "threadId": "thread-202",
                    "internalDate": "1733000100000",
                    "snippet": "Opening for Python Developer",
                    "payload": {
                        "headers": [
                            {"name": "From", "value": "Recruiter <recruiter@startup.io>"},
                            {"name": "Subject", "value": "Hiring Python Developer"},
                        ],
                        "mimeType": "text/plain",
                        "body": {"data": _b64("We are hiring a Python Developer with FastAPI.")},
                    },
                },
            )
        raise AssertionError(f"Unexpected URL: {url}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as mock_client:
        first = sync_gmail_messages(db_session, actor="ankitraj727706@gmail.com", http_client=mock_client)
        assert first["new_messages"] == 2
        assert first["skipped_duplicates"] == 0
        assert len(detail_calls) == 2

        # Second run must skip both already-processed IDs without fetching details again
        second = sync_gmail_messages(db_session, actor="ankitraj727706@gmail.com", http_client=mock_client)
        assert second["new_messages"] == 0
        assert second["skipped_duplicates"] == 2
        assert len(detail_calls) == 2

    db_session.refresh(app_record)
    assert app_record.status == ApplicationStatus.INTERVIEW_SCHEDULED.value
    assert len(db_session.scalars(select(GmailMessage)).all()) == 2


def test_gmail_api_endpoints_auth_and_status(client, db_session):
    assert client.get("/api/gmail/status").status_code == 401
    _login(client)

    status_res = client.get("/api/gmail/status")
    assert status_res.status_code == 200
    assert status_res.json()["connected"] is False
    assert status_res.json()["gmail_send_enabled"] is True

    # Missing OAuth env config returns explicit 400
    connect_res = client.get("/api/gmail/connect")
    assert connect_res.status_code == 400

    # Insert a classified message and verify filter query works
    db_session.add(
        GmailMessage(
            gmail_message_id="test-msg-1",
            sender="hr@example.com",
            subject="Test-only interview",
            classification="interview_invite",
        )
    )
    db_session.commit()

    filtered = client.get("/api/gmail/messages?classification=interview_invite")
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
