import httpx
from sqlalchemy import select

from conftest import TEST_PASSWORD
from app.jobs.discovery import discover_jobs, promote_gmail_message_to_job
from app.jobs.verification import verify_hr_contact
from app.models.enums import ApplicationStatus, ContactVerificationStatus
from app.models.gmail_message import GmailMessage
from app.models.job import JobOpportunity


def _login(client):
    res = client.post(
        "/api/auth/login",
        json={"email": "ankitraj727706@gmail.com", "password": TEST_PASSWORD},
    )
    assert res.status_code == 200


def test_contact_verification_levels():
    # Official source + valid MX -> Verified
    email, status, mx = verify_hr_contact(
        hr_email="careers@acme.io",
        official_posting_source=True,
        company_url="https://acme.io/careers",
        perform_mx_check=True,
        mx_checker=lambda _d: True,
    )
    assert email == "careers@acme.io"
    assert status == ContactVerificationStatus.VERIFIED
    assert mx is True

    # Third-party source + mismatched domain + valid MX -> Public-unverified
    email2, status2, mx2 = verify_hr_contact(
        hr_email="recruiter@agency.com",
        official_posting_source=False,
        company_url="https://acme.io/jobs/1",
        perform_mx_check=True,
        mx_checker=lambda _d: True,
    )
    assert email2 == "recruiter@agency.com"
    assert status2 == ContactVerificationStatus.PUBLIC_UNVERIFIED
    assert mx2 is True

    # Failed MX -> Unknown
    _, status3, mx3 = verify_hr_contact(
        hr_email="hr@invalid-domain.example",
        official_posting_source=True,
        perform_mx_check=True,
        mx_checker=lambda _d: False,
    )
    assert status3 == ContactVerificationStatus.UNKNOWN
    assert mx3 is False

    # Missing email -> Unknown
    _, status4, _ = verify_hr_contact(None, official_posting_source=True)
    assert status4 == ContactVerificationStatus.UNKNOWN


def test_discover_jobs_from_remotive_greenhouse_and_lever_fixtures(db_session):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith("https://remotive.com/api/remote-jobs"):
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": 9001,
                            "url": "https://remotive.com/remote-jobs/software-dev/backend-9001",
                            "title": "Java Spring Boot Developer",
                            "company_name": "CloudFin Pvt. Ltd.",
                            "candidate_required_location": "India / Remote",
                            "salary": "₹60,000/month",
                            "description": "<p>Hiring fresher 0-1 years with Java, Spring Boot, PostgreSQL. Send CV to hiring@cloudfin.io</p>",
                        },
                        {
                            "id": 9002,
                            "url": "https://remotive.com/remote-jobs/software-dev/react-9002",
                            "title": "React Developer",
                            "company_name": "NoEmail Labs",
                            "candidate_required_location": "Remote",
                            "description": "<p>Apply via portal only. React, TypeScript, REST APIs.</p>",
                        },
                    ]
                },
            )
        if url.startswith("https://boards-api.greenhouse.io/v1/boards/demo-corp/jobs"):
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": 555,
                            "title": "Python FastAPI Engineer",
                            "absolute_url": "https://boards.greenhouse.io/demo-corp/jobs/555",
                            "location": {"name": "Bengaluru, India"},
                            "content": "<p>Build FastAPI microservices with Python and Docker. Contact talent@democorp.com</p>",
                        }
                    ]
                },
            )
        if url.startswith("https://api.lever.co/v0/postings/lever-demo"):
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "lev-1",
                        "text": "Full Stack Engineer",
                        "hostedUrl": "https://jobs.lever.co/lever-demo/lev-1",
                        "categories": {"location": "Noida, India"},
                        "descriptionPlain": "React.js, Node.js, MySQL, 0-1 years.",
                    }
                ],
            )
        raise AssertionError(f"Unexpected URL: {url}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as mock_client:
        summary = discover_jobs(
            db=db_session,
            actor="ankitraj727706@gmail.com",
            keywords=["Java", "Python"],
            sources=["remotive"],
            greenhouse_boards=["demo-corp"],
            lever_boards=["lever-demo"],
            perform_mx_check=True,
            mx_checker=lambda _d: True,
            http_client=mock_client,
        )
        # Re-running same discovery deduplicates all 4 jobs
        second_run = discover_jobs(
            db=db_session,
            actor="ankitraj727706@gmail.com",
            keywords=["Java", "Python"],
            sources=["remotive"],
            greenhouse_boards=["demo-corp"],
            lever_boards=["lever-demo"],
            perform_mx_check=True,
            mx_checker=lambda _d: True,
            http_client=mock_client,
        )

    assert summary["added"] == 4
    assert summary["verified_contacts"] == 2
    assert summary["apply_via_url"] == 2
    assert second_run["added"] == 0
    assert second_run["skipped_duplicates"] == 4

    jobs = db_session.scalars(select(JobOpportunity)).all()
    no_email_job = next(j for j in jobs if j.company_name == "NoEmail Labs")
    assert no_email_job.status == ApplicationStatus.APPLY_VIA_URL.value
    assert no_email_job.contact_verification_status == ContactVerificationStatus.UNKNOWN.value


def test_promote_gmail_message_and_manual_job_endpoint(client, db_session):
    _login(client)

    msg = GmailMessage(
        gmail_message_id="gmail-rec-1",
        sender="HR <hr@examplecorp.in>",
        subject="Hiring Java Developer at ExampleCorp",
        body_preview="We are looking for Java, Spring Boot developer in Noida.",
        classification="recruiter_invite",
        extracted_company="ExampleCorp",
        extracted_role="Java Developer",
        extracted_hr_email="hr@examplecorp.in",
    )
    db_session.add(msg)
    db_session.commit()
    db_session.refresh(msg)

    job = promote_gmail_message_to_job(
        db=db_session,
        actor="ankitraj727706@gmail.com",
        gmail_message_id=msg.id,
        perform_mx_check=True,
        mx_checker=lambda _d: True,
    )
    assert job.contact_verification_status == ContactVerificationStatus.VERIFIED.value
    assert job.status == ApplicationStatus.DISCOVERED.value

    list_res = client.get("/api/jobs")
    assert list_res.status_code == 200
    assert list_res.json()["total"] == 1
