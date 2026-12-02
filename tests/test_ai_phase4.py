import json

import httpx
import pytest
from fastapi import HTTPException

from app.ai.base import EmailDraftResult, JobAnalysisResult
from app.ai.claim_validator import ClaimValidationError, validate_email_claims
from app.ai.gemini_provider import GeminiProvider
from app.ai.service import analyze_job_with_ai, generate_application_draft
from app.models.enums import ApplicationStatus, ContactVerificationStatus
from app.models.job import JobOpportunity


@pytest.mark.anyio
async def test_gemini_provider_parses_structured_json_and_requires_key():
    no_key = GeminiProvider(api_key="")
    with pytest.raises(HTTPException) as exc_info:
        await no_key.analyze_job({}, {})
    assert exc_info.value.status_code == 400

    async def handler(request: httpx.Request) -> httpx.Response:
        assert "generativelanguage.googleapis.com" in str(request.url)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "relevance_score": 88,
                                            "matched_skills": ["Java", "Spring Boot", "PostgreSQL"],
                                            "missing_skills": ["Docker"],
                                            "experience_compatibility": "Strong fit for 0-1 year",
                                            "location_compatibility": "Noida match",
                                            "recommendation": "Apply with DRDO Java backend highlight.",
                                            "should_apply": True,
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        provider = GeminiProvider(api_key="test-only-gemini-key", http_client=mock_client)
        result = await provider.analyze_job({"skills": ["Java"]}, {"job_title": "Java Developer"})

    assert result.relevance_score == 88
    assert result.should_apply is True
    assert "Spring Boot" in result.matched_skills


def test_claim_validator_blocks_hallucinations_and_accepts_grounded_email():
    profile_ctx = {
        "education": "B.Tech AI & DS",
        "skills": ["Java", "Spring Boot", "React.js", "FastAPI", "PostgreSQL"],
        "experience": [
            {"organization": "DRDO - ISSA", "role": "Java Full-Stack Developer Intern", "duration": "6 months"}
        ],
        "projects": [{"name": "Bharat AI Wealth", "description": "AI wealth management platform"}],
        "resume_text": "",
    }

    grounded = EmailDraftResult(
        subject="Application for Java Developer – Ankit Raj",
        body=(
            "Dear Team,\n\nI am applying for the Java Developer role at FinTech Corp. "
            "During my 6 months at DRDO (ISSA), I built Java and Spring Boot REST services with PostgreSQL.\n"
            "LinkedIn: https://www.linkedin.com/in/ankit-raj-9ba726259/"
        ),
        highlighted_skills=["Java", "Spring Boot", "PostgreSQL"],
        referenced_experience=["DRDO - ISSA"],
    )
    validated = validate_email_claims(grounded, profile_ctx, "FinTech Corp", "Java Developer")
    assert validated.subject == grounded.subject

    hallucinated_skill = EmailDraftResult(
        subject="Application for Java Developer at FinTech Corp",
        body="I have production Kubernetes and Rust experience at FinTech Corp for Java Developer.",
        highlighted_skills=["Kubernetes"],
        referenced_experience=[],
    )
    with pytest.raises(ClaimValidationError):
        validate_email_claims(hallucinated_skill, profile_ctx, "FinTech Corp", "Java Developer")

    inflated_years = EmailDraftResult(
        subject="Application for Java Developer at FinTech Corp",
        body="With 5+ years of professional experience in Java Developer roles at FinTech Corp...",
        highlighted_skills=["Java"],
        referenced_experience=[],
    )
    with pytest.raises(ClaimValidationError):
        validate_email_claims(inflated_years, profile_ctx, "FinTech Corp", "Java Developer")


@pytest.mark.anyio
async def test_generate_draft_creates_pending_approval_and_blocks_low_fit(db_session):
    async def handler(request: httpx.Request) -> httpx.Response:
        body_str = request.content.decode("utf-8")
        if "draft_email" in body_str or "Write a natural" in body_str:
            payload = {
                "subject": "Application for Java Developer – Ankit Raj",
                "body": (
                    "Dear Hiring Team,\n\nI am excited to apply for Java Developer at AcmeFin. "
                    "I worked on Java and Spring Boot during my DRDO ISSA internship.\n"
                    "GitHub: https://github.com/ankitraj111\n"
                    "LinkedIn: https://www.linkedin.com/in/ankit-raj-9ba726259/"
                ),
                "highlighted_skills": ["Java", "Spring Boot"],
                "referenced_experience": ["DRDO"],
            }
        else:
            should_apply = "Senior 5+ years" not in body_str
            payload = {
                "relevance_score": 85 if should_apply else 25,
                "matched_skills": ["Java", "Spring Boot"] if should_apply else [],
                "missing_skills": [] if should_apply else ["5+ years experience"],
                "experience_compatibility": "Good fit" if should_apply else "Underqualified",
                "location_compatibility": "Noida match",
                "recommendation": "Apply" if should_apply else "Skip",
                "should_apply": should_apply,
            }
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]},
        )

    good_job = JobOpportunity(
        company_name="AcmeFin",
        normalized_company="acmefin",
        job_title="Java Developer",
        normalized_job_title="java developer",
        description="Looking for fresher Java Developer with Spring Boot.",
        job_url="https://acmefin.example/jobs/1",
        source_type="greenhouse",
        hr_email="careers@acmefin.example",
        contact_verification_status=ContactVerificationStatus.VERIFIED.value,
        mx_valid=True,
        status=ApplicationStatus.DISCOVERED.value,
    )
    senior_job = JobOpportunity(
        company_name="SeniorCorp",
        normalized_company="seniorcorp",
        job_title="Staff Architect",
        normalized_job_title="staff architect",
        description="Senior 5+ years required.",
        job_url="https://seniorcorp.example/jobs/1",
        source_type="greenhouse",
        hr_email="hr@seniorcorp.example",
        contact_verification_status=ContactVerificationStatus.VERIFIED.value,
        mx_valid=True,
        status=ApplicationStatus.DISCOVERED.value,
    )
    db_session.add_all([good_job, senior_job])
    db_session.commit()

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        provider = GeminiProvider(api_key="test-only-key", http_client=mock_client)

        analyzed = await analyze_job_with_ai(db_session, good_job.id, "ankitraj727706@gmail.com", provider=provider)
        assert analyzed.relevance_score == 85
        assert analyzed.status == ApplicationStatus.ANALYZED.value

        app_draft = await generate_application_draft(
            db_session, good_job.id, "ankitraj727706@gmail.com", provider=provider
        )
        assert app_draft.status == ApplicationStatus.PENDING_APPROVAL.value
        assert app_draft.approval_hash is None

        with pytest.raises(HTTPException) as exc_info:
            await generate_application_draft(
                db_session, senior_job.id, "ankitraj727706@gmail.com", provider=provider
            )
        assert exc_info.value.status_code == 400
