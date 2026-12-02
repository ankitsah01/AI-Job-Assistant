from typing import Any, Dict, Optional

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.base import AIProvider, JobAnalysisResult
from app.ai.claim_validator import ClaimValidationError, validate_email_claims
from app.ai.gemini_provider import get_ai_provider
from app.database.seed import seed_initial_data
from app.models.application import Application
from app.models.enums import ApplicationStatus, ContactVerificationStatus
from app.models.job import JobOpportunity
from app.models.profile import CandidateProfile
from app.models.resume import ResumeVersion
from app.jobs.verification import normalize_company_name, normalize_job_title
from app.services.audit_service import log_audit_event


def build_profile_context(db: Session) -> Dict[str, Any]:
    profile = db.scalar(select(CandidateProfile).limit(1))
    if profile is None:
        profile = seed_initial_data(db)

    default_resume = db.scalar(
        select(ResumeVersion).where(ResumeVersion.is_default.is_(True)).limit(1)
    )

    skills = list(profile.skills)
    resume_text = ""
    if default_resume is not None:
        if default_resume.extracted_skills:
            # Merge resume skills first as primary source of truth
            merged = list(dict.fromkeys([*default_resume.extracted_skills, *skills]))
            skills = merged
        resume_text = default_resume.extracted_text or ""

    return {
        "profile_id": profile.id,
        "full_name": profile.full_name,
        "email": profile.email,
        "phone": profile.phone,
        "location": profile.location,
        "education": profile.education,
        "experience": profile.experience,
        "projects": profile.projects,
        "skills": skills,
        "github_url": profile.github_url,
        "portfolio_url": profile.portfolio_url,
        "linkedin_url": profile.linkedin_url,
        "target_roles": profile.target_roles,
        "preferred_locations": profile.preferred_locations,
        "experience_preference": profile.experience_preference,
        "work_modes": profile.work_modes,
        "resume_text": resume_text[:6000],
        "default_resume_id": default_resume.id if default_resume else None,
    }


def select_best_resume(db: Session, job: JobOpportunity, requested_resume_id: Optional[int] = None) -> Optional[ResumeVersion]:
    if requested_resume_id is not None:
        resume = db.get(ResumeVersion, requested_resume_id)
        if resume is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Selected resume not found.")
        return resume

    resumes = db.scalars(select(ResumeVersion).order_by(ResumeVersion.is_default.desc(), ResumeVersion.id.asc())).all()
    if not resumes:
        return None

    title_lower = job.job_title.lower()
    for resume in resumes:
        cat = resume.category.lower()
        if cat != "general" and cat in title_lower:
            return resume
    return resumes[0]


async def analyze_job_with_ai(
    db: Session,
    job_id: int,
    actor: str,
    provider: Optional[AIProvider] = None,
) -> JobOpportunity:
    job = db.get(JobOpportunity, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job opportunity not found.")

    profile_ctx = build_profile_context(db)
    job_ctx = {
        "company_name": job.company_name,
        "job_title": job.job_title,
        "description": job.description[:5000],
        "required_skills": job.required_skills,
        "experience_requirement": job.experience_requirement,
        "location": job.location,
        "work_mode": job.work_mode,
    }

    ai = provider or get_ai_provider()
    analysis = await ai.analyze_job(profile_ctx, job_ctx)

    job.relevance_score = analysis.relevance_score
    job.matched_skills = analysis.matched_skills
    job.missing_skills = analysis.missing_skills
    job.experience_compatibility = analysis.experience_compatibility
    job.location_compatibility = analysis.location_compatibility
    job.ai_recommendation = analysis.recommendation
    if job.status == ApplicationStatus.DISCOVERED.value:
        job.status = ApplicationStatus.ANALYZED.value

    db.commit()
    db.refresh(job)
    log_audit_event(
        db,
        actor=actor,
        action="job_analyzed_by_ai",
        entity_type="job",
        entity_id=str(job.id),
        details={"score": analysis.relevance_score, "should_apply": analysis.should_apply},
    )
    return job


async def generate_application_draft(
    db: Session,
    job_id: int,
    actor: str,
    resume_id: Optional[int] = None,
    provider: Optional[AIProvider] = None,
) -> Application:
    job = db.get(JobOpportunity, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job opportunity not found.")

    if not job.hr_email or job.contact_verification_status == ContactVerificationStatus.UNKNOWN.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No valid HR email found for this job. Use 'Apply via URL' instead.",
        )

    existing_app = db.scalar(select(Application).where(Application.job_id == job.id))
    if existing_app is not None and existing_app.status in {
        ApplicationStatus.SENT.value,
        ApplicationStatus.REPLIED.value,
        ApplicationStatus.INTERVIEW_SCHEDULED.value,
    }:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An application for this job has already been sent.",
        )

    profile_ctx = build_profile_context(db)
    selected_resume = select_best_resume(db, job, requested_resume_id=resume_id)
    if selected_resume and selected_resume.extracted_text:
        profile_ctx["resume_text"] = selected_resume.extracted_text[:6000]
        if selected_resume.extracted_skills:
            profile_ctx["skills"] = list(
                dict.fromkeys([*selected_resume.extracted_skills, *profile_ctx["skills"]])
            )

    job_ctx = {
        "company_name": job.company_name,
        "job_title": job.job_title,
        "description": job.description[:5000],
        "required_skills": job.required_skills,
        "location": job.location,
        "work_mode": job.work_mode,
    }

    ai = provider or get_ai_provider()
    if job.relevance_score is None:
        analysis = await ai.analyze_job(profile_ctx, job_ctx)
        job.relevance_score = analysis.relevance_score
        job.matched_skills = analysis.matched_skills
        job.missing_skills = analysis.missing_skills
        job.experience_compatibility = analysis.experience_compatibility
        job.location_compatibility = analysis.location_compatibility
        job.ai_recommendation = analysis.recommendation
    else:
        analysis = JobAnalysisResult(
            relevance_score=job.relevance_score,
            matched_skills=job.matched_skills,
            missing_skills=job.missing_skills,
            experience_compatibility=job.experience_compatibility or "Compatible",
            location_compatibility=job.location_compatibility or "Compatible",
            recommendation=job.ai_recommendation or "Proceed",
            should_apply=job.relevance_score >= 50,
        )

    if not analysis.should_apply:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Essential qualifications or experience requirements do not match; draft blocked.",
        )

    draft = await ai.draft_email(profile_ctx, job_ctx, analysis)
    try:
        validate_email_claims(
            draft=draft,
            profile_context=profile_ctx,
            company_name=job.company_name,
            job_title=job.job_title,
        )
    except ClaimValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"AI draft failed hallucination check: {exc}",
        ) from exc

    norm_company = normalize_company_name(job.company_name)
    norm_title = normalize_job_title(job.job_title)

    if existing_app is None:
        app_record = Application(
            job_id=job.id,
            company_name=job.company_name,
            normalized_company=norm_company,
            job_title=job.job_title,
            normalized_job_title=norm_title,
            recipient_email=job.hr_email,
            contact_verification_status=job.contact_verification_status,
            email_subject=draft.subject,
            email_body=draft.body,
            resume_id=selected_resume.id if selected_resume else None,
            status=ApplicationStatus.PENDING_APPROVAL.value,
            approval_hash=None,
            approved_at=None,
        )
        db.add(app_record)
    else:
        existing_app.recipient_email = job.hr_email
        existing_app.contact_verification_status = job.contact_verification_status
        existing_app.email_subject = draft.subject
        existing_app.email_body = draft.body
        existing_app.resume_id = selected_resume.id if selected_resume else None
        existing_app.status = ApplicationStatus.PENDING_APPROVAL.value
        existing_app.approval_hash = None
        existing_app.approved_at = None
        app_record = existing_app

    job.status = ApplicationStatus.PENDING_APPROVAL.value
    db.commit()
    db.refresh(app_record)

    log_audit_event(
        db,
        actor=actor,
        action="application_draft_generated",
        entity_type="application",
        entity_id=str(app_record.id),
        details={"job_id": job.id, "resume_id": app_record.resume_id},
    )
    return app_record
