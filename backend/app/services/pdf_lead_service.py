import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import httpx
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.base import AIProvider, ExtractedPdfLead, JobAnalysisResult
from app.ai.claim_validator import ClaimValidationError, validate_email_claims
from app.ai.gemini_provider import get_ai_provider
from app.ai.service import build_profile_context
from app.config import settings
from app.gmail.sender import send_approved_application
from app.jobs.verification import (
    extract_skills_from_text,
    normalize_company_name,
    normalize_job_title,
    verify_hr_contact,
)
from app.models.application import Application
from app.models.enums import ApplicationStatus, ContactVerificationStatus
from app.models.job import JobOpportunity
from app.models.pdf_lead import PdfLeadBatch, PdfLeadItem
from app.models.profile import CandidateProfile
from app.models.resume import ResumeVersion
from app.resume.service import get_resume_bytes, validate_and_parse_pdf
from app.services.approval_service import SENT_ACTIVE_STATUSES, approve_application
from app.services.audit_service import log_audit_event


def _resolve_resume_for_batch(
    db: Session, requested_resume_id: Optional[int], require_resume: bool
) -> Optional[ResumeVersion]:
    if requested_resume_id is not None:
        resume = db.get(ResumeVersion, requested_resume_id)
        if resume is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Selected resume not found.")
        get_resume_bytes(resume, db=db)
        return resume

    default_resume = db.scalar(
        select(ResumeVersion).order_by(ResumeVersion.is_default.desc(), ResumeVersion.id.asc()).limit(1)
    )
    if default_resume is None:
        if require_resume:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Upload a PDF resume in Resume Manager before auto-sending applications.",
            )
        return None
    get_resume_bytes(default_resume, db=db)
    return default_resume


def _company_in_cooldown(db: Session, normalized_company: str) -> Optional[int]:
    profile = db.scalar(select(CandidateProfile).limit(1))
    cooldown_days = profile.company_cooldown_days if profile else settings.company_cooldown_days
    cutoff = datetime.now(timezone.utc) - timedelta(days=cooldown_days)
    recent = db.scalar(
        select(Application).where(
            Application.normalized_company == normalized_company,
            Application.status.in_(SENT_ACTIVE_STATUSES),
            Application.sent_at.is_not(None),
            Application.sent_at >= cutoff,
        )
    )
    return cooldown_days if recent is not None else None


async def _analyze_lead(
    ai: AIProvider,
    profile_ctx: Dict[str, Any],
    lead: ExtractedPdfLead,
) -> JobAnalysisResult:
    if lead.job_description.strip():
        job_ctx = {
            "company_name": lead.company_name,
            "job_title": lead.job_title,
            "description": lead.job_description[:5000],
            "required_skills": extract_skills_from_text(lead.job_description),
            "experience_requirement": None,
            "location": None,
            "work_mode": None,
        }
        return await ai.analyze_job(profile_ctx, job_ctx)

    return JobAnalysisResult(
        relevance_score=80,
        matched_skills=list(profile_ctx.get("skills") or [])[:8],
        missing_skills=[],
        experience_compatibility="Aligned with candidate profile",
        location_compatibility="Compatible",
        recommendation="Direct lead from uploaded PDF.",
        should_apply=True,
    )


async def process_lead_pdf(
    db: Session,
    filename: str,
    content: bytes,
    actor: str,
    auto_send: bool = False,
    resume_id: Optional[int] = None,
    provider: Optional[AIProvider] = None,
    http_client: Optional[httpx.Client] = None,
    mx_checker=None,
) -> PdfLeadBatch:
    """Parse an uploaded lead PDF, generate personalized emails, and optionally send via Gmail."""
    extracted_text, sha256_hash = validate_and_parse_pdf(content)
    if not extracted_text:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded PDF contains no readable text.",
        )

    selected_resume = _resolve_resume_for_batch(db, resume_id, require_resume=auto_send)
    profile_ctx = build_profile_context(db)
    if selected_resume and selected_resume.extracted_text:
        profile_ctx["resume_text"] = selected_resume.extracted_text[:6000]
        if selected_resume.extracted_skills:
            profile_ctx["skills"] = list(
                dict.fromkeys([*selected_resume.extracted_skills, *profile_ctx["skills"]])
            )

    ai = provider or get_ai_provider()
    extraction = await ai.extract_leads_from_pdf(extracted_text)

    batch = PdfLeadBatch(
        filename=filename[:255] or "leads.pdf",
        sha256_hash=sha256_hash,
        mode="auto_send" if auto_send else "review",
        resume_id=selected_resume.id if selected_resume else None,
        total_extracted=len(extraction.leads),
    )
    db.add(batch)
    db.flush()

    for lead in extraction.leads:
        company_name = lead.company_name.strip()[:200] or "Unknown Company"
        job_title = (lead.job_title or "Software Engineer").strip()[:200]
        norm_company = normalize_company_name(company_name)
        norm_title = normalize_job_title(job_title)

        cleaned_email, verification_status, mx_valid = verify_hr_contact(
            lead.hr_email,
            official_posting_source=True,
            perform_mx_check=True,
            mx_checker=mx_checker,
        )
        if not cleaned_email or verification_status == ContactVerificationStatus.UNKNOWN.value:
            batch.failed_count += 1
            db.add(
                PdfLeadItem(
                    batch_id=batch.id,
                    company_name=company_name,
                    recruiter_name=lead.recruiter_name,
                    hr_email=lead.hr_email,
                    job_title=job_title,
                    job_description=lead.job_description,
                    additional_instructions=lead.additional_instructions,
                    outcome="invalid_email",
                    detail="Missing or invalid email address, or domain MX check failed.",
                )
            )
            continue

        existing_job = db.scalar(
            select(JobOpportunity).where(
                JobOpportunity.normalized_company == norm_company,
                JobOpportunity.normalized_job_title == norm_title,
            )
        )
        existing_app = db.scalar(
            select(Application).where(
                Application.normalized_company == norm_company,
                Application.normalized_job_title == norm_title,
            )
        )
        if existing_job is not None or existing_app is not None:
            batch.skipped_count += 1
            db.add(
                PdfLeadItem(
                    batch_id=batch.id,
                    company_name=company_name,
                    recruiter_name=lead.recruiter_name,
                    hr_email=cleaned_email,
                    job_title=job_title,
                    job_description=lead.job_description,
                    additional_instructions=lead.additional_instructions,
                    job_id=existing_job.id if existing_job else None,
                    application_id=existing_app.id if existing_app else None,
                    outcome="skipped_duplicate",
                    detail="Duplicate application: already discovered or applied for this company and role.",
                )
            )
            continue

        cooldown_days = _company_in_cooldown(db, norm_company)
        if cooldown_days is not None:
            batch.skipped_count += 1
            db.add(
                PdfLeadItem(
                    batch_id=batch.id,
                    company_name=company_name,
                    recruiter_name=lead.recruiter_name,
                    hr_email=cleaned_email,
                    job_title=job_title,
                    job_description=lead.job_description,
                    additional_instructions=lead.additional_instructions,
                    outcome="skipped_cooldown",
                    detail=f"Company cooldown active ({cooldown_days} days).",
                )
            )
            continue

        try:
            analysis = await _analyze_lead(ai, profile_ctx, lead)
            job = JobOpportunity(
                company_name=company_name,
                normalized_company=norm_company,
                job_title=job_title,
                normalized_job_title=norm_title,
                description=lead.job_description.strip() or f"Application for {job_title} at {company_name}.",
                required_skills=extract_skills_from_text(lead.job_description),
                job_url=f"pdf-upload://{batch.id}/{norm_company.replace(' ', '-')}",
                source_type="pdf_upload",
                hr_email=cleaned_email,
                contact_source=f"Uploaded PDF: {batch.filename}",
                contact_verification_status=verification_status,
                mx_valid=mx_valid,
                status=ApplicationStatus.ANALYZED.value,
                relevance_score=analysis.relevance_score,
                matched_skills=analysis.matched_skills,
                missing_skills=analysis.missing_skills,
                experience_compatibility=analysis.experience_compatibility,
                location_compatibility=analysis.location_compatibility,
                ai_recommendation=analysis.recommendation,
            )
            db.add(job)
            db.flush()

            job_ctx = {
                "company_name": company_name,
                "job_title": job_title,
                "recruiter_name": lead.recruiter_name,
                "description": job.description[:5000],
                "additional_instructions": lead.additional_instructions,
                "required_skills": job.required_skills,
            }
            draft = await ai.draft_email(profile_ctx, job_ctx, analysis)
            validate_email_claims(
                draft=draft,
                profile_context=profile_ctx,
                company_name=company_name,
                job_title=job_title,
            )

            app_record = Application(
                job_id=job.id,
                company_name=company_name,
                normalized_company=norm_company,
                job_title=job_title,
                normalized_job_title=norm_title,
                recipient_email=cleaned_email,
                contact_verification_status=verification_status,
                email_subject=draft.subject.strip(),
                email_body=draft.body.strip(),
                resume_id=selected_resume.id if selected_resume else None,
                status=ApplicationStatus.PENDING_APPROVAL.value,
            )
            db.add(app_record)
            job.status = ApplicationStatus.PENDING_APPROVAL.value
            db.flush()

            item = PdfLeadItem(
                batch_id=batch.id,
                company_name=company_name,
                recruiter_name=lead.recruiter_name,
                hr_email=cleaned_email,
                job_title=job_title,
                job_description=lead.job_description,
                additional_instructions=lead.additional_instructions,
                job_id=job.id,
                application_id=app_record.id,
                outcome="drafted",
            )
            db.add(item)
            db.flush()

            if auto_send:
                try:
                    approve_application(db, app_record.id, actor=actor, mx_checker=mx_checker)
                    send_approved_application(
                        db,
                        app_record.id,
                        actor=actor,
                        idempotency_key=f"pdf-batch-{batch.id}-item-{item.id}-{uuid.uuid4().hex[:8]}",
                        http_client=http_client,
                        mx_checker=mx_checker,
                    )
                    item.outcome = "sent"
                    item.detail = "Sent via Gmail with resume attached."
                    batch.sent_count += 1
                except HTTPException as exc:
                    item.outcome = "failed"
                    item.detail = str(exc.detail)
                    batch.failed_count += 1
            else:
                batch.drafts_created += 1

        except (ClaimValidationError, HTTPException, ValueError) as exc:
            detail_msg = str(exc.detail) if isinstance(exc, HTTPException) else str(exc)
            batch.failed_count += 1
            db.add(
                PdfLeadItem(
                    batch_id=batch.id,
                    company_name=company_name,
                    recruiter_name=lead.recruiter_name,
                    hr_email=cleaned_email,
                    job_title=job_title,
                    job_description=lead.job_description,
                    additional_instructions=lead.additional_instructions,
                    outcome="failed",
                    detail=detail_msg,
                )
            )

    if batch.failed_count > 0 and (batch.sent_count > 0 or batch.drafts_created > 0):
        batch.status = "partial"
    elif batch.failed_count > 0 and batch.sent_count == 0 and batch.drafts_created == 0 and batch.skipped_count == 0:
        batch.status = "failed"
    else:
        batch.status = "completed"

    db.commit()
    db.refresh(batch)

    log_audit_event(
        db,
        actor=actor,
        action="pdf_leads_processed",
        entity_type="pdf_lead_batch",
        entity_id=str(batch.id),
        details={
            "filename": batch.filename,
            "mode": batch.mode,
            "total_extracted": batch.total_extracted,
            "drafts_created": batch.drafts_created,
            "sent_count": batch.sent_count,
            "failed_count": batch.failed_count,
            "skipped_count": batch.skipped_count,
        },
    )
    return batch


def send_batch_pending_applications(
    db: Session,
    batch_id: int,
    actor: str,
    http_client: Optional[httpx.Client] = None,
    mx_checker=None,
) -> PdfLeadBatch:
    """Approve and send all pending drafted applications inside a PDF lead batch."""
    batch = db.get(PdfLeadBatch, batch_id)
    if batch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="PDF lead batch not found.")

    items: List[PdfLeadItem] = list(
        db.scalars(select(PdfLeadItem).where(PdfLeadItem.batch_id == batch_id).order_by(PdfLeadItem.id.asc())).all()
    )
    for item in items:
        if not item.application_id or item.outcome not in {"drafted", "failed"}:
            continue
        app_record = db.get(Application, item.application_id)
        if app_record is None or app_record.status in SENT_ACTIVE_STATUSES:
            continue
        try:
            if app_record.status != ApplicationStatus.APPROVED.value:
                approve_application(db, app_record.id, actor=actor, mx_checker=mx_checker)
            send_approved_application(
                db,
                app_record.id,
                actor=actor,
                idempotency_key=f"pdf-batch-{batch.id}-send-{item.id}-{uuid.uuid4().hex[:8]}",
                http_client=http_client,
                mx_checker=mx_checker,
            )
            if item.outcome == "drafted" and batch.drafts_created > 0:
                batch.drafts_created -= 1
            elif item.outcome == "failed" and batch.failed_count > 0:
                batch.failed_count -= 1
            item.outcome = "sent"
            item.detail = "Approved and sent via Gmail."
            batch.sent_count += 1
        except HTTPException as exc:
            if item.outcome == "drafted":
                if batch.drafts_created > 0:
                    batch.drafts_created -= 1
                batch.failed_count += 1
            item.outcome = "failed"
            item.detail = str(exc.detail)

    db.commit()
    db.refresh(batch)
    return batch
