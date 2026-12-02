from datetime import datetime, timedelta, timezone

import fitz
import httpx
import pytest
from sqlalchemy import select

from conftest import TEST_PASSWORD
from app.ai.base import (
    AIProvider,
    EmailDraftResult,
    ExtractedPdfLead,
    JobAnalysisResult,
    PdfLeadExtractionResult,
)
from app.config import settings
from app.gmail.oauth import GMAIL_READONLY_SCOPE, GMAIL_SEND_SCOPE
from app.models.application import Application
from app.models.enums import ApplicationStatus
from app.models.oauth_token import OAuthToken
from app.models.pdf_lead import PdfLeadItem
from app.resume.service import create_resume_version
from app.services.crypto_service import encrypt_secret
from app.services.pdf_lead_service import (
    process_lead_pdf,
    process_manual_leads,
    send_batch_pending_applications,
    send_single_lead_item,
    skip_single_lead_item,
)


def _make_pdf(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    return doc.tobytes()


class FakeLeadAIProvider(AIProvider):
    async def analyze_job(self, profile_context: dict, job_context: dict) -> JobAnalysisResult:
        if "Senior Principal Architect" in job_context.get("job_title", ""):
            return JobAnalysisResult(
                relevance_score=32,
                matched_skills=["Java"],
                missing_skills=["Kubernetes", "Terraform"],
                experience_compatibility="Requires 8+ years experience",
                location_compatibility="Compatible",
                recommendation="Requires senior experience beyond fresher/0-2yr profile.",
                should_apply=False,
            )
        return JobAnalysisResult(
            relevance_score=88,
            matched_skills=["Java", "Spring Boot", "FastAPI"],
            missing_skills=[],
            experience_compatibility="Aligned",
            location_compatibility="Compatible",
            recommendation="Strong backend match.",
            should_apply=True,
        )

    async def draft_email(
        self, profile_context: dict, job_context: dict, analysis: JobAnalysisResult
    ) -> EmailDraftResult:
        recruiter = job_context.get("recruiter_name") or "Hiring Team"
        company = job_context["company_name"]
        role = job_context["job_title"]
        return EmailDraftResult(
            subject=f"Application for {role} at {company} - Ankit Raj",
            body=(
                f"Dear {recruiter},\n\n"
                f"I am applying for the {role} role at {company}. "
                "My Java and Spring Boot internship at DRDO (ISSA) and Full Stack work at Madhav Immigration Pvt. Ltd. align well.\n\n"
                "Best regards,\nAnkit Raj"
            ),
            highlighted_skills=["Java", "Spring Boot"],
            referenced_experience=["DRDO (ISSA)"],
        )

    async def extract_leads_from_pdf(
        self, document_text: str, pdf_bytes=None
    ) -> PdfLeadExtractionResult:
        assert "Acme Cloud" in document_text
        return PdfLeadExtractionResult(
            leads=[
                ExtractedPdfLead(
                    company_name="Acme Cloud",
                    recruiter_name="Priya Sharma",
                    hr_email="priya@acmecloud.io",
                    job_title="Java Backend Developer",
                    job_description="Looking for Java, Spring Boot, REST APIs, and PostgreSQL.",
                    additional_instructions="Mention availability to join immediately.",
                ),
                ExtractedPdfLead(
                    company_name="Beta Labs",
                    recruiter_name=None,
                    hr_email="invalid-domain@badmx.invalid",
                    job_title="Python Developer",
                    job_description="Python and FastAPI backend role.",
                ),
                ExtractedPdfLead(
                    company_name="Acme Cloud Pvt Ltd",
                    recruiter_name="Priya Sharma",
                    hr_email="priya@acmecloud.io",
                    job_title="Java Backend Developer",
                    job_description="Duplicate listing.",
                ),
            ]
        )


@pytest.mark.anyio
async def test_process_lead_pdf_review_and_send_all(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path))
    create_resume_version(
        db=db_session,
        actor="ankitraj727706@gmail.com",
        original_filename="Ankit_Raj_Resume.pdf",
        content=_make_pdf("Ankit Raj\nJava, Spring Boot, FastAPI, PostgreSQL"),
        version_name="Backend Resume",
        category="backend",
        is_default=True,
    )
    db_session.add(
        OAuthToken(
            provider="gmail",
            account_email="ankitrajsah727706@gmail.com",
            encrypted_access_token=encrypt_secret("valid-access"),
            encrypted_refresh_token=encrypt_secret("valid-refresh"),
            scopes=[GMAIL_READONLY_SCOPE, GMAIL_SEND_SCOPE],
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
    )
    db_session.commit()

    lead_pdf = _make_pdf("Company: Acme Cloud\nHR: Priya Sharma\nEmail: priya@acmecloud.io\nRole: Java Backend Developer")

    batch = await process_lead_pdf(
        db=db_session,
        filename="companies.pdf",
        content=lead_pdf,
        actor="ankitraj727706@gmail.com",
        auto_send=False,
        provider=FakeLeadAIProvider(),
        mx_checker=lambda domain: domain == "acmecloud.io",
    )

    assert batch.total_extracted == 3
    assert batch.drafts_created == 1
    assert batch.failed_count == 1
    assert batch.skipped_count == 1
    assert batch.sent_count == 0

    apps = db_session.scalars(select(Application)).all()
    assert len(apps) == 1
    assert apps[0].recipient_email == "priya@acmecloud.io"
    assert apps[0].status == ApplicationStatus.PENDING_APPROVAL.value
    assert "Priya Sharma" in apps[0].email_body

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "msg-pdf-1", "threadId": "thr-pdf-1"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as mock_client:
        updated = send_batch_pending_applications(
            db=db_session,
            batch_id=batch.id,
            actor="ankitraj727706@gmail.com",
            http_client=mock_client,
            mx_checker=lambda domain: domain == "acmecloud.io",
        )

    assert updated.sent_count == 1
    assert updated.drafts_created == 0
    db_session.refresh(apps[0])
    assert apps[0].status == ApplicationStatus.SENT.value
    assert apps[0].gmail_message_id == "msg-pdf-1"


@pytest.mark.anyio
async def test_process_lead_pdf_auto_send_mode(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path))
    create_resume_version(
        db=db_session,
        actor="ankitraj727706@gmail.com",
        original_filename="Ankit_Raj_Resume.pdf",
        content=_make_pdf("Ankit Raj\nJava, Spring Boot, FastAPI, PostgreSQL"),
        version_name="Backend Resume",
        category="backend",
        is_default=True,
    )
    db_session.add(
        OAuthToken(
            provider="gmail",
            account_email="ankitrajsah727706@gmail.com",
            encrypted_access_token=encrypt_secret("valid-access"),
            encrypted_refresh_token=encrypt_secret("valid-refresh"),
            scopes=[GMAIL_READONLY_SCOPE, GMAIL_SEND_SCOPE],
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
    )
    db_session.commit()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "msg-auto-1", "threadId": "thr-auto-1"})

    lead_pdf = _make_pdf("Company: Acme Cloud\nHR: Priya Sharma\nEmail: priya@acmecloud.io")
    with httpx.Client(transport=httpx.MockTransport(handler)) as mock_client:
        batch = await process_lead_pdf(
            db=db_session,
            filename="auto_leads.pdf",
            content=lead_pdf,
            actor="ankitraj727706@gmail.com",
            auto_send=True,
            provider=FakeLeadAIProvider(),
            http_client=mock_client,
            mx_checker=lambda domain: domain == "acmecloud.io",
        )

    assert batch.sent_count == 1
    assert batch.drafts_created == 0
    assert batch.failed_count == 1
    assert batch.skipped_count == 1


def test_leads_endpoints_require_auth_and_list_batches(client):
    unauth = client.get("/api/leads/batches")
    assert unauth.status_code == 401

    login = client.post(
        "/api/auth/login",
        json={"email": "ankitraj727706@gmail.com", "password": TEST_PASSWORD},
    )
    assert login.status_code == 200

    listed = client.get("/api/leads/batches")
    assert listed.status_code == 200
    assert listed.json() == {"items": [], "total": 0}


@pytest.mark.anyio
async def test_manual_leads_eligibility_and_one_by_one_send(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path))
    create_resume_version(
        db=db_session,
        actor="ankitraj727706@gmail.com",
        original_filename="Ankit_Raj_Resume.pdf",
        content=_make_pdf("Ankit Raj\nJava, Spring Boot, FastAPI, PostgreSQL"),
        version_name="Backend Resume",
        category="backend",
        is_default=True,
    )
    db_session.add(
        OAuthToken(
            provider="gmail",
            account_email="ankitrajsah727706@gmail.com",
            encrypted_access_token=encrypt_secret("valid-access"),
            encrypted_refresh_token=encrypt_secret("valid-refresh"),
            scopes=[GMAIL_READONLY_SCOPE, GMAIL_SEND_SCOPE],
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
    )
    db_session.commit()

    leads = [
        ExtractedPdfLead(
            company_name="Nimbus Backend",
            recruiter_name="Asha",
            hr_email="asha@nimbus.io",
            job_title="Java Backend Developer",
            job_description="Java, Spring Boot, PostgreSQL microservices.",
        ),
        ExtractedPdfLead(
            company_name="Vertex Cloud",
            recruiter_name="Raj",
            hr_email="raj@vertex.io",
            job_title="Senior Principal Architect",
            job_description="8+ years Kubernetes & Terraform architect.",
        ),
        ExtractedPdfLead(
            company_name="SkipWorks",
            recruiter_name="Neha",
            hr_email="neha@skipworks.io",
            job_title="Backend Engineer",
            job_description="Spring Boot and REST APIs.",
        ),
    ]

    batch = await process_manual_leads(
        db=db_session,
        leads=leads,
        actor="ankitraj727706@gmail.com",
        auto_send=False,
        provider=FakeLeadAIProvider(),
        mx_checker=lambda _domain: True,
    )

    assert batch.total_extracted == 3
    assert batch.drafts_created == 2
    assert batch.skipped_count == 1  # Vertex Cloud marked ineligible

    items = db_session.scalars(
        select(PdfLeadItem).where(PdfLeadItem.batch_id == batch.id).order_by(PdfLeadItem.id.asc())
    ).all()
    assert items[0].eligibility_status == "eligible"
    assert items[0].relevance_score == 88
    assert items[1].eligibility_status == "ineligible"
    assert items[1].outcome == "not_eligible"
    assert items[1].relevance_score == 32

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "msg-single-1", "threadId": "thr-single-1"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as mock_client:
        after_send = send_single_lead_item(
            db=db_session,
            item_id=items[0].id,
            actor="ankitraj727706@gmail.com",
            http_client=mock_client,
            mx_checker=lambda _domain: True,
        )
    assert after_send.sent_count == 1
    assert after_send.drafts_created == 1

    after_skip = skip_single_lead_item(db=db_session, item_id=items[2].id, actor="ankitraj727706@gmail.com")
    assert after_skip.drafts_created == 0
    assert after_skip.skipped_count == 2


class EmptyLeadsAIProvider(FakeLeadAIProvider):
    async def extract_leads_from_pdf(
        self, document_text: str, pdf_bytes=None
    ) -> PdfLeadExtractionResult:
        return PdfLeadExtractionResult(leads=[])


@pytest.mark.anyio
async def test_process_lead_pdf_regex_fallback_and_mailto_links(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path))
    create_resume_version(
        db=db_session,
        actor="ankitraj727706@gmail.com",
        original_filename="Ankit_Raj_Resume.pdf",
        content=_make_pdf("Ankit Raj\nJava, Spring Boot, FastAPI, PostgreSQL"),
        version_name="Backend Resume",
        category="backend",
        is_default=True,
    )
    db_session.commit()

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Job Sheet\nApply Now")
    page.insert_link(
        {
            "kind": fitz.LINK_URI,
            "from": fitz.Rect(72, 80, 150, 100),
            "uri": "mailto:talent@sheetcorp.io",
        }
    )
    pdf_bytes = doc.tobytes()

    batch = await process_lead_pdf(
        db=db_session,
        filename="job_sheet.pdf",
        content=pdf_bytes,
        actor="ankitraj727706@gmail.com",
        auto_send=False,
        provider=EmptyLeadsAIProvider(),
        mx_checker=lambda domain: domain == "sheetcorp.io",
    )

    assert batch.total_extracted == 1
    assert batch.drafts_created == 1
    items = db_session.scalars(select(PdfLeadItem).where(PdfLeadItem.batch_id == batch.id)).all()
    assert len(items) == 1
    assert items[0].hr_email == "talent@sheetcorp.io"
    assert items[0].eligibility_status == "eligible"


@pytest.mark.anyio
async def test_process_iris_style_job_sheet_filters_profile_and_extracts_urls(
    db_session, tmp_path, monkeypatch
):
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path))
    create_resume_version(
        db=db_session,
        actor="ankitraj727706@gmail.com",
        original_filename="Ankit_Raj_Resume.pdf",
        content=_make_pdf("Ankit Raj\nJava, Spring Boot, FastAPI, PostgreSQL"),
        version_name="Backend Resume",
        category="backend",
        is_default=True,
    )
    db_session.commit()

    doc = fitz.open()
    page = doc.new_page()
    rows = [
        ("Company", "Role", "Domain", "Apply", "Added", None),
        ("Parspec", "Software Engineer - 1 (Backend)", "Software engineering", "Apply ->", "19 Nov 2026", "https://irisjobs.live/parspec-backend"),
        ("Rubrik", "Software Engineer - Winter Intern", "Software engineering", "Apply ->", "21 Nov 2026", "https://irisjobs.live/rubrik-intern"),
        ("Capco", "Senior Principal Architect", "Software engineering", "Apply ->", "24 Nov 2026", "https://irisjobs.live/capco-senior"),
        ("Xometry", "Accounts Payable Specialist", "Finance & accounting", "Apply ->", "16 Nov 2026", "https://irisjobs.live/xometry-fin"),
        ("CloudCraft", "Java Full Stack Developer", "Software engineering", "Apply ->", "25 Nov 2026", "mailto:jobs@cloudcraft.io"),
        ("Stripe", "Software Engineer, New Grad", "Software engineering", "Apply ->", "21 Nov 2026", "https://irisjobs.live/stripe-newgrad"),
    ]
    for idx, (comp, role, dom, app_txt, added, link_uri) in enumerate(rows):
        y = 72 + idx * 24
        page.insert_text((40, y), comp)
        page.insert_text((150, y), role)
        page.insert_text((340, y), dom)
        page.insert_text((450, y), app_txt)
        page.insert_text((510, y), added)
        if link_uri:
            page.insert_link(
                {
                    "kind": fitz.LINK_URI,
                    "from": fitz.Rect(445, y - 10, 495, y + 6),
                    "uri": link_uri,
                }
            )

    sheet_pdf = doc.tobytes()
    batch = await process_lead_pdf(
        db=db_session,
        filename="Bengaluru_jobs.pdf",
        content=sheet_pdf,
        actor="ankitraj727706@gmail.com",
        auto_send=False,
        provider=FakeLeadAIProvider(),
        mx_checker=lambda domain: domain == "cloudcraft.io",
    )

    # Finance and Senior roles filtered out; 4 profile-matched roles kept (3 portal URLs + 1 email)
    assert batch.total_extracted == 4
    assert batch.drafts_created == 1
    items = db_session.scalars(
        select(PdfLeadItem).where(PdfLeadItem.batch_id == batch.id).order_by(PdfLeadItem.id.asc())
    ).all()
    outcomes = {i.company_name: (i.outcome, i.apply_url, i.hr_email) for i in items}
    assert outcomes["CloudCraft"] == ("drafted", None, "jobs@cloudcraft.io")
    assert outcomes["Parspec"] == ("apply_via_url", "https://irisjobs.live/parspec-backend", None)
    assert outcomes["Rubrik"] == ("apply_via_url", "https://irisjobs.live/rubrik-intern", None)
    assert outcomes["Stripe"] == ("apply_via_url", "https://irisjobs.live/stripe-newgrad", None)


@pytest.mark.anyio
async def test_process_dense_3pt_sheet_without_per_row_links(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path))
    create_resume_version(
        db=db_session,
        actor="ankitraj727706@gmail.com",
        original_filename="Ankit_Raj_Resume.pdf",
        content=_make_pdf("Ankit Raj\nJava, Spring Boot, FastAPI, PostgreSQL"),
        version_name="Backend Resume",
        category="backend",
        is_default=True,
    )
    db_session.commit()

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((30, 30), "Try it free at irisjobs.live -> Bengaluru jobs, by domain", fontsize=5)
    dense_lines = [
        "Hevodata Associate Software Development Engineer (SDE) Intern Software engineering Apply -> 22 Sept 2026",
        "Parspec Software Engineer - 1 (Backend) Software engineering Apply -> 19 Nov 2026",
        "Capco Senior Principal Architect Software engineering Apply -> 24 Nov 2026",
        "Xometry Accounts Payable Specialist Finance & accounting Apply -> 16 Nov 2026",
        "SuperApp Software Engineer, Backend (Early Careers) Software engineering Apply -> 9 Nov 2026",
        "Meesho Manager - Branding Other roles Apply -> 11 Nov 2026",
    ]
    for i, line in enumerate(dense_lines):
        # Simulate ultra-dense 3pt-tall rows (250 rows/page) with no per-row link annotations
        page.insert_text((30, 50 + i * 3.2), line, fontsize=2.5)

    batch = await process_lead_pdf(
        db=db_session,
        filename="dense_iris_sheet.pdf",
        content=doc.tobytes(),
        actor="ankitraj727706@gmail.com",
        auto_send=False,
        provider=FakeLeadAIProvider(),
    )

    assert batch.total_extracted == 3
    items = db_session.scalars(
        select(PdfLeadItem).where(PdfLeadItem.batch_id == batch.id).order_by(PdfLeadItem.id.asc())
    ).all()
    assert [i.company_name for i in items] == ["Hevodata", "Parspec", "SuperApp"]
    assert all(i.outcome == "apply_via_url" for i in items)
    assert all(i.apply_url == "https://irisjobs.live" for i in items)


@pytest.mark.anyio
async def test_sheet_batch_uses_single_analyze_jobs_batch_call(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path))
    create_resume_version(
        db=db_session,
        actor="ankitraj727706@gmail.com",
        original_filename="Ankit_Raj_Resume.pdf",
        content=_make_pdf("Ankit Raj\nJava, Spring Boot, FastAPI, Python, React, PostgreSQL"),
        version_name="Backend Resume",
        category="backend",
        is_default=True,
    )
    db_session.commit()

    class CountingBatchAIProvider(FakeLeadAIProvider):
        def __init__(self) -> None:
            self.batch_calls = 0
            self.batch_sizes = []
            self.direct_single_calls = 0

        async def analyze_job(self, profile_context: dict, job_context: dict) -> JobAnalysisResult:
            self.direct_single_calls += 1
            return await super().analyze_job(profile_context, job_context)

        async def analyze_jobs_batch(self, profile_context: dict, job_contexts: list) -> list:
            self.batch_calls += 1
            self.batch_sizes.append(len(job_contexts))
            return [await super(CountingBatchAIProvider, self).analyze_job(profile_context, jc) for jc in job_contexts]

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((30, 30), "Try it free at irisjobs.live -> Bengaluru jobs, by domain", fontsize=5)
    for i in range(30):
        line = f"TechCorp{i} Software Engineer - Backend (Python FastAPI) Software engineering Apply -> 20 Nov 2026"
        page.insert_text((30, 50 + i * 3.2), line, fontsize=2.5)

    provider = CountingBatchAIProvider()
    batch = await process_lead_pdf(
        db=db_session,
        filename="large_iris_sheet.pdf",
        content=doc.tobytes(),
        actor="ankitraj727706@gmail.com",
        auto_send=False,
        provider=provider,
    )

    assert batch.total_extracted == 25
    assert provider.batch_calls == 1
    assert provider.batch_sizes == [25]
    assert provider.direct_single_calls == 0
