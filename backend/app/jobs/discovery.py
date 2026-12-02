from typing import Any, Dict, List, Optional

import httpx
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.jobs.sources import (
    DiscoveredJobItem,
    fetch_adzuna_jobs,
    fetch_arbeitnow_jobs,
    fetch_ashby_jobs,
    fetch_greenhouse_jobs,
    fetch_jooble_jobs,
    fetch_jsearch_jobs,
    fetch_lever_jobs,
    fetch_remotive_jobs,
)
from app.jobs.verification import (
    check_domain_mx,
    extract_emails_from_text,
    extract_experience_requirement,
    extract_skills_from_text,
    infer_work_mode,
    normalize_company_name,
    normalize_job_title,
    verify_hr_contact,
)
from app.models.enums import ApplicationStatus, ContactVerificationStatus
from app.models.gmail_message import GmailMessage
from app.models.job import JobOpportunity
from app.services.audit_service import log_audit_event


def _persist_job_item(
    db: Session,
    item: DiscoveredJobItem,
    perform_mx_check: bool = True,
    mx_checker=check_domain_mx,
) -> Optional[JobOpportunity]:
    norm_company = normalize_company_name(item.company_name)
    norm_title = normalize_job_title(item.job_title)
    if not norm_company or not norm_title or not item.job_url:
        return None

    existing = db.scalar(
        select(JobOpportunity).where(
            JobOpportunity.normalized_company == norm_company,
            JobOpportunity.normalized_job_title == norm_title,
        )
    )
    if existing is not None:
        return None

    verified_email, verification_status, mx_valid = verify_hr_contact(
        hr_email=item.hr_email,
        official_posting_source=item.official_posting_source,
        company_url=item.company_url or item.job_url,
        perform_mx_check=perform_mx_check,
        mx_checker=mx_checker,
    )

    initial_status = (
        ApplicationStatus.DISCOVERED.value
        if verification_status != ContactVerificationStatus.UNKNOWN
        else ApplicationStatus.APPLY_VIA_URL.value
    )

    job = JobOpportunity(
        company_name=item.company_name[:200],
        normalized_company=norm_company[:200],
        job_title=item.job_title[:200],
        normalized_job_title=norm_title[:200],
        description=item.description,
        required_skills=item.required_skills,
        experience_requirement=item.experience_requirement,
        location=item.location,
        work_mode=item.work_mode,
        salary_text=item.salary_text,
        job_url=item.job_url[:1000],
        source_type=item.source_type,
        source_external_id=item.source_external_id,
        hr_email=verified_email,
        contact_source=item.contact_source,
        contact_verification_status=verification_status.value,
        mx_valid=mx_valid,
        status=initial_status,
    )
    db.add(job)
    return job


def discover_jobs(
    db: Session,
    actor: str,
    keywords: List[str],
    location: str = "Noida",
    sources: Optional[List[str]] = None,
    greenhouse_boards: Optional[List[str]] = None,
    lever_boards: Optional[List[str]] = None,
    ashby_boards: Optional[List[str]] = None,
    perform_mx_check: bool = True,
    mx_checker=check_domain_mx,
    http_client: Optional[httpx.Client] = None,
) -> Dict[str, Any]:
    """Run compliant job discovery across selected APIs and public ATS boards."""
    active_sources = set(sources or ["remotive", "arbeitnow", "adzuna", "jooble", "jsearch"])
    collected: List[DiscoveredJobItem] = []

    own_client = http_client is None
    client = http_client or httpx.Client(timeout=20.0, follow_redirects=True)
    try:
        if "remotive" in active_sources:
            collected.extend(fetch_remotive_jobs(keywords, client))
        if "arbeitnow" in active_sources:
            collected.extend(fetch_arbeitnow_jobs(keywords, client))
        if "adzuna" in active_sources:
            collected.extend(fetch_adzuna_jobs(keywords, location, client))
        if "jooble" in active_sources:
            collected.extend(fetch_jooble_jobs(keywords, location, client))
        if "jsearch" in active_sources:
            collected.extend(fetch_jsearch_jobs(keywords, location, client))

        for token in greenhouse_boards or []:
            if token.strip():
                collected.extend(fetch_greenhouse_jobs(token.strip(), client))
        for slug in lever_boards or []:
            if slug.strip():
                collected.extend(fetch_lever_jobs(slug.strip(), client))
        for board in ashby_boards or []:
            if board.strip():
                collected.extend(fetch_ashby_jobs(board.strip(), client))
    finally:
        if own_client:
            client.close()

    added = 0
    skipped_duplicates = 0
    verified_contacts = 0
    apply_via_url_count = 0

    for item in collected:
        created = _persist_job_item(
            db,
            item,
            perform_mx_check=perform_mx_check,
            mx_checker=mx_checker,
        )
        if created is None:
            skipped_duplicates += 1
        else:
            added += 1
            if created.contact_verification_status == ContactVerificationStatus.VERIFIED.value:
                verified_contacts += 1
            if created.status == ApplicationStatus.APPLY_VIA_URL.value:
                apply_via_url_count += 1

    db.commit()

    summary = {
        "fetched_total": len(collected),
        "added": added,
        "skipped_duplicates": skipped_duplicates,
        "verified_contacts": verified_contacts,
        "apply_via_url": apply_via_url_count,
    }
    log_audit_event(db, actor=actor, action="jobs_discovered", entity_type="job", details=summary)
    return summary


def promote_gmail_message_to_job(
    db: Session,
    actor: str,
    gmail_message_id: int,
    perform_mx_check: bool = True,
    mx_checker=check_domain_mx,
) -> JobOpportunity:
    """Create a JobOpportunity from a classified Gmail message."""
    msg = db.get(GmailMessage, gmail_message_id)
    if msg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Gmail message not found.")

    company = msg.extracted_company or "Direct Recruiter"
    role = msg.extracted_role or msg.subject[:120]
    body_text = msg.body_preview or msg.snippet or msg.subject
    hr_email = msg.extracted_hr_email or (extract_emails_from_text(body_text)[0] if extract_emails_from_text(body_text) else None)

    item = DiscoveredJobItem(
        company_name=company,
        job_title=role,
        description=body_text,
        required_skills=extract_skills_from_text(f"{msg.subject} {body_text}"),
        experience_requirement=extract_experience_requirement(body_text),
        location=None,
        work_mode=infer_work_mode(body_text),
        salary_text=None,
        job_url=f"https://mail.google.com/mail/u/0/#inbox/{msg.gmail_message_id}",
        source_type="gmail",
        source_external_id=msg.gmail_message_id,
        hr_email=hr_email,
        contact_source=f"Gmail message {msg.gmail_message_id}" if hr_email else None,
        official_posting_source=bool(hr_email),
    )
    job = _persist_job_item(db, item, perform_mx_check=perform_mx_check, mx_checker=mx_checker)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A job opportunity for this company and role already exists.",
        )
    db.commit()
    db.refresh(job)
    log_audit_event(
        db,
        actor=actor,
        action="job_promoted_from_gmail",
        entity_type="job",
        entity_id=str(job.id),
    )
    return job
