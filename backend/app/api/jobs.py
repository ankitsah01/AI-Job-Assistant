from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.jobs.discovery import discover_jobs, promote_gmail_message_to_job
from app.jobs.verification import (
    extract_skills_from_text,
    normalize_company_name,
    normalize_job_title,
    verify_hr_contact,
)
from app.models.enums import ApplicationStatus, ContactVerificationStatus
from app.models.job import JobOpportunity
from app.models.profile import CandidateProfile
from app.services.audit_service import log_audit_event
from app.services.auth_service import get_current_owner

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


class JobDiscoverRequest(BaseModel):
    keywords: List[str] = Field(default_factory=lambda: ["Java", "Spring Boot", "Full Stack", "Python"])
    location: str = "Noida"
    sources: List[str] = Field(default_factory=lambda: ["remotive", "arbeitnow", "adzuna", "jooble", "jsearch"])
    greenhouse_boards: List[str] = Field(default_factory=list)
    lever_boards: List[str] = Field(default_factory=list)
    ashby_boards: List[str] = Field(default_factory=list)


class ManualJobCreateRequest(BaseModel):
    company_name: str = Field(min_length=1, max_length=200)
    job_title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=10)
    location: Optional[str] = None
    work_mode: Optional[str] = None
    salary_text: Optional[str] = None
    job_url: str = Field(min_length=8, max_length=1000)
    hr_email: Optional[str] = None
    contact_source: Optional[str] = None
    official_posting_source: bool = True


@router.get("")
def list_jobs(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    verification: Optional[str] = Query(default=None),
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    stmt = select(JobOpportunity).order_by(JobOpportunity.discovered_at.desc())
    if status_filter and status_filter != "all":
        stmt = stmt.where(JobOpportunity.status == status_filter)
    if verification and verification != "all":
        stmt = stmt.where(JobOpportunity.contact_verification_status == verification)
    jobs = db.scalars(stmt).all()
    return {"items": jobs, "total": len(jobs)}


@router.post("/discover")
def run_job_discovery(
    payload: Optional[JobDiscoverRequest] = None,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    req = payload or JobDiscoverRequest()
    if not req.keywords:
        profile = db.scalar(select(CandidateProfile).limit(1))
        if profile:
            req.keywords = profile.target_roles[:4]
    return discover_jobs(
        db=db,
        actor=current_owner,
        keywords=req.keywords,
        location=req.location,
        sources=req.sources,
        greenhouse_boards=req.greenhouse_boards,
        lever_boards=req.lever_boards,
        ashby_boards=req.ashby_boards,
    )


@router.post("/manual")
def create_manual_job(
    payload: ManualJobCreateRequest,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    """Save a real job posting you found directly from a company career page."""
    norm_company = normalize_company_name(payload.company_name)
    norm_title = normalize_job_title(payload.job_title)
    existing = db.scalar(
        select(JobOpportunity).where(
            JobOpportunity.normalized_company == norm_company,
            JobOpportunity.normalized_job_title == norm_title,
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This company and job role already exists.",
        )

    verified_email, verification_status, mx_valid = verify_hr_contact(
        hr_email=payload.hr_email,
        official_posting_source=payload.official_posting_source,
        company_url=payload.job_url,
        perform_mx_check=True,
    )
    initial_status = (
        ApplicationStatus.DISCOVERED.value
        if verification_status != ContactVerificationStatus.UNKNOWN
        else ApplicationStatus.APPLY_VIA_URL.value
    )

    job = JobOpportunity(
        company_name=payload.company_name,
        normalized_company=norm_company,
        job_title=payload.job_title,
        normalized_job_title=norm_title,
        description=payload.description,
        required_skills=extract_skills_from_text(payload.description),
        location=payload.location,
        work_mode=payload.work_mode,
        salary_text=payload.salary_text,
        job_url=payload.job_url,
        source_type="manual_official",
        hr_email=verified_email,
        contact_source=payload.contact_source or payload.job_url,
        contact_verification_status=verification_status.value,
        mx_valid=mx_valid,
        status=initial_status,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    log_audit_event(db, actor=current_owner, action="job_added_manually", entity_type="job", entity_id=str(job.id))
    return job


@router.post("/from-gmail/{gmail_message_id}")
def promote_from_gmail(
    gmail_message_id: int,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    return promote_gmail_message_to_job(db=db, actor=current_owner, gmail_message_id=gmail_message_id)


@router.post("/{job_id}/verify-contact")
def verify_job_contact(
    job_id: int,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    job = db.get(JobOpportunity, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")

    verified_email, verification_status, mx_valid = verify_hr_contact(
        hr_email=job.hr_email,
        official_posting_source=job.source_type in {"greenhouse", "lever", "ashby", "gmail", "manual_official"},
        company_url=job.job_url,
        perform_mx_check=True,
    )
    job.hr_email = verified_email
    job.contact_verification_status = verification_status.value
    job.mx_valid = mx_valid
    if verification_status == ContactVerificationStatus.UNKNOWN:
        job.status = ApplicationStatus.APPLY_VIA_URL.value
    db.commit()
    db.refresh(job)
    return job
