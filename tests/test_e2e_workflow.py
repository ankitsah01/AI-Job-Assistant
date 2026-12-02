import base64
import json
from datetime import datetime, timedelta, timezone

import fitz
import httpx

from conftest import TEST_PASSWORD
from app.ai.gemini_provider import GeminiProvider
from app.config import settings
from app.gmail.oauth import GMAIL_READONLY_SCOPE, GMAIL_SEND_SCOPE
from app.models.enums import ApplicationStatus
from app.models.oauth_token import OAuthToken
from app.services.crypto_service import encrypt_secret


def _make_pdf(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    return doc.tobytes()


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def test_full_end_to_end_job_application_lifecycle(client, db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path))

    # 1. Login
    login_res = client.post(
        "/api/auth/login",
        json={"email": "ankitraj727706@gmail.com", "password": TEST_PASSWORD},
    )
    assert login_res.status_code == 200

    # 2. Upload PDF resume
    pdf_bytes = _make_pdf(
        "Ankit Raj\nJava, Spring Boot, React.js, FastAPI, PostgreSQL\nDRDO ISSA Intern"
    )
    upload_res = client.post(
        "/api/resumes/upload",
        files={"file": ("Ankit_Raj_CV.pdf", pdf_bytes, "application/pdf")},
        data={"version_name": "Java Full Stack CV", "category": "java", "is_default": "true"},
    )
    assert upload_res.status_code == 200
    resume_id = upload_res.json()["id"]

    # 3. Connect Gmail token (Read + Send)
    db_session.add(
        OAuthToken(
            provider="gmail",
            account_email="ankitraj727706@gmail.com",
            encrypted_access_token=encrypt_secret("e2e-access-token"),
            encrypted_refresh_token=encrypt_secret("e2e-refresh-token"),
            scopes=[GMAIL_READONLY_SCOPE, GMAIL_SEND_SCOPE],
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
    )
    db_session.commit()

    # 4. Add official job posting (mock MX check via monkeypatch)
    monkeypatch.setattr("app.api.jobs.verify_hr_contact", lambda **kw: (
        "careers@nexatech.io",
        __import__("app.models.enums", fromlist=["ContactVerificationStatus"]).ContactVerificationStatus.VERIFIED,
        True,
    ))
    job_res = client.post(
        "/api/jobs/manual",
        json={
            "company_name": "NexaTech Solutions",
            "job_title": "Java Developer",
            "description": "Hiring Java Developer with Spring Boot and PostgreSQL (0-1 years).",
            "location": "Noida",
            "job_url": "https://nexatech.io/careers/java-dev",
            "hr_email": "careers@nexatech.io",
        },
    )
    assert job_res.status_code == 200
    job_id = job_res.json()["id"]

    # 5. Analyze & Draft Email with mocked GeminiProvider
    async def gemini_handler(request: httpx.Request) -> httpx.Response:
        prompt = request.content.decode("utf-8")
        if "Write a natural" in prompt:
            payload = {
                "subject": "Application for Java Developer – Ankit Raj",
                "body": (
                    "Dear NexaTech Solutions Hiring Team,\n\n"
                    "I am applying for the Java Developer role at NexaTech Solutions. "
                    "During my 6-month Java Full-Stack internship at DRDO (ISSA), I worked with Java, Spring Boot, and PostgreSQL.\n\n"
                    "LinkedIn: https://www.linkedin.com/in/ankit-raj-9ba726259/"
                ),
                "highlighted_skills": ["Java", "Spring Boot", "PostgreSQL"],
                "referenced_experience": ["DRDO (ISSA)"],
            }
        else:
            payload = {
                "relevance_score": 92,
                "matched_skills": ["Java", "Spring Boot", "PostgreSQL"],
                "missing_skills": [],
                "experience_compatibility": "Strong 0-1 year match",
                "location_compatibility": "Noida exact match",
                "recommendation": "Strong match — draft personalized email.",
                "should_apply": True,
            }
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]},
        )

    mock_async_client = httpx.AsyncClient(transport=httpx.MockTransport(gemini_handler))
    monkeypatch.setattr(
        "app.ai.service.get_ai_provider",
        lambda: GeminiProvider(api_key="test-only-gemini", http_client=mock_async_client),
    )

    analyze_res = client.post(f"/api/ai/jobs/{job_id}/analyze")
    assert analyze_res.status_code == 200
    assert analyze_res.json()["relevance_score"] == 92

    draft_res = client.post(f"/api/ai/jobs/{job_id}/draft-email", json={"resume_id": resume_id})
    assert draft_res.status_code == 200
    app_id = draft_res.json()["id"]
    assert draft_res.json()["status"] == ApplicationStatus.PENDING_APPROVAL.value

    # 6. Edit Email in Pending Approvals -> must keep status Pending Approval & clear hash
    edit_res = client.patch(
        f"/api/applications/{app_id}",
        json={"email_subject": "Application for Java Developer – Ankit Raj (DRDO Intern)"},
    )
    assert edit_res.status_code == 200
    assert edit_res.json()["approval_hash"] is None
    assert edit_res.json()["status"] == ApplicationStatus.PENDING_APPROVAL.value

    # 7. Approve & Send via mocked Gmail REST API
    monkeypatch.setattr("app.services.approval_service.check_domain_mx", lambda _d: True)
    monkeypatch.setattr("app.gmail.sender.check_domain_mx", lambda _d: True)

    def gmail_send_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/messages/send"):
            return httpx.Response(200, json={"id": "e2e-msg-1", "threadId": "e2e-thread-1"})
        if "users/me/messages?" in url:
            return httpx.Response(200, json={"messages": [{"id": "reply-msg-1"}]})
        if "/messages/reply-msg-1" in url:
            return httpx.Response(
                200,
                json={
                    "id": "reply-msg-1",
                    "threadId": "e2e-thread-1",
                    "internalDate": "1733100000000",
                    "snippet": "Interview scheduled",
                    "payload": {
                        "headers": [
                            {"name": "From", "value": "NexaTech HR <careers@nexatech.io>"},
                            {"name": "Subject", "value": "Re: Application for Java Developer"},
                        ],
                        "mimeType": "text/plain",
                        "body": {"data": _b64("Hi Ankit, we would like to schedule your technical interview tomorrow.")},
                    },
                },
            )
        raise AssertionError(f"Unexpected URL: {url}")

    orig_client = httpx.Client
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **_kw: orig_client(transport=httpx.MockTransport(gmail_send_handler)),
    )

    send_res = client.post(
        f"/api/applications/{app_id}/approve-and-send",
        headers={"Idempotency-Key": "e2e-send-1"},
    )
    assert send_res.status_code == 200
    assert send_res.json()["status"] == ApplicationStatus.SENT.value
    assert send_res.json()["gmail_message_id"] == "e2e-msg-1"

    # 8. Sync Gmail reply -> automatically transitions Sent application to Interview Scheduled
    sync_res = client.post("/api/gmail/sync", json={"max_results": 10})
    assert sync_res.status_code == 200
    assert sync_res.json()["new_messages"] == 1

    apps_res = client.get("/api/applications").json()["items"]
    assert apps_res[0]["status"] == ApplicationStatus.INTERVIEW_SCHEDULED.value

    overview = client.get("/api/dashboard/overview").json()
    assert overview["total_jobs_discovered"] == 1
    assert overview["relevant_jobs"] == 1
    assert overview["pending_approvals"] == 0
    assert overview["applications_sent"] == 1
    assert overview["interview_invitations"] == 1
    assert overview["response_rate"] == 100.0
