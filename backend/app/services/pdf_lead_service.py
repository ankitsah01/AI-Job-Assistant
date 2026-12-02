import asyncio
import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import httpx
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.base import AIProvider, EmailDraftResult, ExtractedPdfLead, JobAnalysisResult
from app.ai.claim_validator import ClaimValidationError, validate_email_claims
from app.ai.gemini_provider import get_ai_provider
from app.ai.service import build_profile_context
from app.config import settings
from app.gmail.sender import send_approved_application
from app.jobs.verification import (
    extract_emails_from_text,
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
from app.resume.service import extract_rich_lead_pdf, get_resume_bytes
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
    description = lead.job_description.strip() or (
        f"Job Title: {lead.job_title}\nCompany: {lead.company_name}\n"
        f"{lead.additional_instructions or ''}"
    ).strip()
    job_ctx = {
        "company_name": lead.company_name,
        "job_title": lead.job_title,
        "description": description[:5000],
        "required_skills": extract_skills_from_text(description),
        "experience_requirement": None,
        "location": None,
        "work_mode": None,
    }
    return await ai.analyze_job(profile_ctx, job_ctx)


def _send_lead_item_record(
    db: Session,
    batch: PdfLeadBatch,
    item: PdfLeadItem,
    app_record: Application,
    actor: str,
    http_client: Optional[httpx.Client] = None,
    mx_checker=None,
) -> bool:
    """Approve and send a single lead item's application, updating batch counters."""
    was_drafted = item.outcome in {"drafted", "not_eligible"}
    was_failed = item.outcome == "failed"
    try:
        if app_record.status != ApplicationStatus.APPROVED.value:
            approve_application(db, app_record.id, actor=actor, mx_checker=mx_checker)
        send_approved_application(
            db,
            app_record.id,
            actor=actor,
            idempotency_key=f"pdf-batch-{batch.id}-item-{item.id}-{uuid.uuid4().hex[:8]}",
            http_client=http_client,
            mx_checker=mx_checker,
        )
        if was_drafted and batch.drafts_created > 0:
            batch.drafts_created -= 1
        elif was_failed and batch.failed_count > 0:
            batch.failed_count -= 1
        item.outcome = "sent"
        item.detail = "Sent via Gmail with resume attached."
        batch.sent_count += 1
        return True
    except HTTPException as exc:
        if was_drafted and batch.drafts_created > 0:
            batch.drafts_created -= 1
        if not was_failed:
            batch.failed_count += 1
        item.outcome = "failed"
        item.detail = str(exc.detail)
        return False


def _refresh_batch_status(batch: PdfLeadBatch) -> None:
    if batch.failed_count > 0 and (batch.sent_count > 0 or batch.drafts_created > 0):
        batch.status = "partial"
    elif (
        batch.failed_count > 0
        and batch.sent_count == 0
        and batch.drafts_created == 0
        and batch.skipped_count == 0
    ):
        batch.status = "failed"
    else:
        batch.status = "completed"


def _fallback_leads_from_emails(extracted_text: str) -> List[ExtractedPdfLead]:
    """Deterministic fallback when AI returns empty leads despite emails existing in PDF."""
    emails = extract_emails_from_text(extracted_text)
    if not emails:
        return []
    lines = [ln.strip() for ln in (extracted_text or "").splitlines() if ln.strip()]
    fallback: List[ExtractedPdfLead] = []
    for addr in emails:
        context_lines = [ln for ln in lines if addr in ln.lower()]
        context = " ".join(context_lines[:2])
        domain_root = addr.split("@", 1)[1].split(".", 1)[0].replace("-", " ").title()
        fallback.append(
            ExtractedPdfLead(
                company_name=domain_root or "Company",
                recruiter_name=None,
                hr_email=addr,
                job_title="Software Engineer",
                job_description=context or f"Direct HR contact extracted from uploaded PDF ({addr}).",
            )
        )
    return fallback


async def _evaluate_and_draft_lead(
    sem: asyncio.Semaphore,
    ai: AIProvider,
    profile_ctx: Dict[str, Any],
    lead: ExtractedPdfLead,
    company_name: str,
    job_title: str,
) -> Dict[str, Any]:
    async with sem:
        analysis = await _analyze_lead(ai, profile_ctx, lead)
        description = lead.job_description.strip() or f"Application for {job_title} at {company_name}."
        job_ctx = {
            "company_name": company_name,
            "job_title": job_title,
            "recruiter_name": lead.recruiter_name,
            "description": description[:5000],
            "additional_instructions": lead.additional_instructions,
            "required_skills": extract_skills_from_text(description),
        }
        draft = await ai.draft_email(profile_ctx, job_ctx, analysis)
        validate_email_claims(
            draft=draft,
            profile_context=profile_ctx,
            company_name=company_name,
            job_title=job_title,
        )
        return {"analysis": analysis, "draft": draft, "description": description}


async def _process_leads_batch(
    db: Session,
    filename: str,
    sha256_hash: str,
    leads: List[ExtractedPdfLead],
    actor: str,
    auto_send: bool = False,
    resume_id: Optional[int] = None,
    provider: Optional[AIProvider] = None,
    http_client: Optional[httpx.Client] = None,
    mx_checker=None,
) -> PdfLeadBatch:
    selected_resume = _resolve_resume_for_batch(db, resume_id, require_resume=auto_send)
    profile_ctx = build_profile_context(db)
    if selected_resume and selected_resume.extracted_text:
        profile_ctx["resume_text"] = selected_resume.extracted_text[:6000]
        if selected_resume.extracted_skills:
            profile_ctx["skills"] = list(
                dict.fromkeys([*selected_resume.extracted_skills, *profile_ctx["skills"]])
            )

    ai = provider or get_ai_provider()
    batch = PdfLeadBatch(
        filename=filename[:255] or "leads.pdf",
        sha256_hash=sha256_hash,
        mode="auto_send" if auto_send else "review",
        resume_id=selected_resume.id if selected_resume else None,
        total_extracted=len(leads),
    )
    db.add(batch)
    db.flush()

    ready_for_ai: List[Dict[str, Any]] = []
    seen_batch_keys = set()

    for lead in leads:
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
                    eligibility_status="invalid_email",
                    eligibility_reason="Missing or invalid email address, or domain MX check failed.",
                    outcome="invalid_email",
                    detail="Missing or invalid email address, or domain MX check failed.",
                )
            )
            continue

        if (norm_company, norm_title) in seen_batch_keys:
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
                    eligibility_status="duplicate",
                    eligibility_reason="Duplicate company and role within this batch.",
                    outcome="skipped_duplicate",
                    detail="Duplicate application within uploaded batch.",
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
                    eligibility_status="duplicate",
                    eligibility_reason="Already discovered or applied for this company and role.",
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
                    eligibility_status="cooldown",
                    eligibility_reason=f"Company cooldown active ({cooldown_days} days).",
                    outcome="skipped_cooldown",
                    detail=f"Company cooldown active ({cooldown_days} days).",
                )
            )
            continue

        seen_batch_keys.add((norm_company, norm_title))
        ready_for_ai.append(
            {
                "lead": lead,
                "company_name": company_name,
                "job_title": job_title,
                "norm_company": norm_company,
                "norm_title": norm_title,
                "cleaned_email": cleaned_email,
                "verification_status": verification_status,
                "mx_valid": mx_valid,
            }
        )

    sem = asyncio.Semaphore(4)
    ai_results = await asyncio.gather(
        *[
            _evaluate_and_draft_lead(
                sem=sem,
                ai=ai,
                profile_ctx=profile_ctx,
                lead=entry["lead"],
                company_name=entry["company_name"],
                job_title=entry["job_title"],
            )
            for entry in ready_for_ai
        ],
        return_exceptions=True,
    )

    for entry, ai_res in zip(ready_for_ai, ai_results):
        lead = entry["lead"]
        company_name = entry["company_name"]
        job_title = entry["job_title"]
        norm_company = entry["norm_company"]
        norm_title = entry["norm_title"]
        cleaned_email = entry["cleaned_email"]
        verification_status = entry["verification_status"]
        mx_valid = entry["mx_valid"]

        if isinstance(ai_res, BaseException):
            detail_msg = str(ai_res.detail) if isinstance(ai_res, HTTPException) else str(ai_res)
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
                    eligibility_status="failed",
                    eligibility_reason=detail_msg,
                    outcome="failed",
                    detail=detail_msg,
                )
            )
            continue

        analysis: JobAnalysisResult = ai_res["analysis"]
        draft: EmailDraftResult = ai_res["draft"]
        description: str = ai_res["description"]
        is_eligible = bool(analysis.should_apply and analysis.relevance_score >= 50)
        eligibility_status = "eligible" if is_eligible else "ineligible"

        job = JobOpportunity(
            company_name=company_name,
            normalized_company=norm_company,
            job_title=job_title,
            normalized_job_title=norm_title,
            description=description,
            required_skills=extract_skills_from_text(description),
            job_url=f"pdf-upload://{batch.id}/{norm_company.replace(' ', '-')}",
            source_type="pdf_upload",
            hr_email=cleaned_email,
            contact_source=f"Uploaded Lead: {batch.filename}",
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

        initial_app_status = (
            ApplicationStatus.PENDING_APPROVAL.value
            if is_eligible
            else ApplicationStatus.SAVED_FOR_LATER.value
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
            status=initial_app_status,
        )
        db.add(app_record)
        job.status = initial_app_status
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
            relevance_score=analysis.relevance_score,
            matched_skills=analysis.matched_skills,
            missing_skills=analysis.missing_skills,
            eligibility_status=eligibility_status,
            eligibility_reason=analysis.recommendation,
            outcome="drafted" if is_eligible else "not_eligible",
            detail=(
                None
                if is_eligible
                else f"Not recommended ({analysis.relevance_score}/100): {analysis.recommendation}"
            ),
        )
        db.add(item)
        db.flush()

        if is_eligible:
            batch.drafts_created += 1
            if auto_send:
                _send_lead_item_record(
                    db,
                    batch,
                    item,
                    app_record,
                    actor=actor,
                    http_client=http_client,
                    mx_checker=mx_checker,
                )
        else:
            batch.skipped_count += 1

    _refresh_batch_status(batch)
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
    """Parse an uploaded lead PDF, evaluate eligibility, draft personalized emails, and optionally send."""
    extracted_text, sha256_hash = extract_rich_lead_pdf(content)

    ai = provider or get_ai_provider()
    extraction = await ai.extract_leads_from_pdf(extracted_text, pdf_bytes=content)
    leads = extraction.leads or _fallback_leads_from_emails(extracted_text)
    return await _process_leads_batch(
        db=db,
        filename=filename,
        sha256_hash=sha256_hash,
        leads=leads,
        actor=actor,
        auto_send=auto_send,
        resume_id=resume_id,
        provider=ai,
        http_client=http_client,
        mx_checker=mx_checker,
    )


async def process_manual_leads(
    db: Session,
    leads: List[ExtractedPdfLead],
    actor: str,
    auto_send: bool = False,
    resume_id: Optional[int] = None,
    provider: Optional[AIProvider] = None,
    http_client: Optional[httpx.Client] = None,
    mx_checker=None,
) -> PdfLeadBatch:
    """Process one or more directly entered company leads (email, position, JD) using the same pipeline."""
    if not leads:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Provide at least one company lead.")
    digest = hashlib.sha256(
        "|".join(f"{l.company_name}:{l.hr_email}:{l.job_title}" for l in leads).encode("utf-8")
    ).hexdigest()
    label = f"Direct Entry ({len(leads)} lead{'s' if len(leads) != 1 else ''})"
    return await _process_leads_batch(
        db=db,
        filename=label,
        sha256_hash=digest,
        leads=leads,
        actor=actor,
        auto_send=auto_send,
        resume_id=resume_id,
        provider=provider,
        http_client=http_client,
        mx_checker=mx_checker,
    )


def send_single_lead_item(
    db: Session,
    item_id: int,
    actor: str,
    http_client: Optional[httpx.Client] = None,
    mx_checker=None,
) -> PdfLeadBatch:
    """Approve and send a single company lead item one-by-one."""
    item = db.get(PdfLeadItem, item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lead item not found.")
    batch = db.get(PdfLeadBatch, item.batch_id)
    if batch is None or not item.application_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No draft application linked to this lead.")

    app_record = db.get(Application, item.application_id)
    if app_record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application draft not found.")
    if app_record.status in SENT_ACTIVE_STATUSES:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Application already sent.")

    sent = _send_lead_item_record(
        db,
        batch,
        item,
        app_record,
        actor=actor,
        http_client=http_client,
        mx_checker=mx_checker,
    )
    if item.eligibility_status == "ineligible" and sent and batch.skipped_count > 0:
        batch.skipped_count -= 1
    _refresh_batch_status(batch)
    db.commit()
    db.refresh(batch)
    if not sent:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=item.detail or "Failed to send.")
    return batch


def skip_single_lead_item(db: Session, item_id: int, actor: str) -> PdfLeadBatch:
    """Skip a drafted lead item so it is excluded from bulk send."""
    item = db.get(PdfLeadItem, item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lead item not found.")
    batch = db.get(PdfLeadBatch, item.batch_id)
    if batch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lead batch not found.")

    if item.outcome == "sent":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot skip an already sent email.")

    if item.outcome == "drafted" and batch.drafts_created > 0:
        batch.drafts_created -= 1
    elif item.outcome == "failed" and batch.failed_count > 0:
        batch.failed_count -= 1

    if item.outcome not in {"skipped", "skipped_duplicate", "skipped_cooldown"}:
        batch.skipped_count += 1
    item.outcome = "skipped"
    item.detail = "Skipped manually by owner."

    if item.application_id:
        app_record = db.get(Application, item.application_id)
        if app_record is not None and app_record.status not in SENT_ACTIVE_STATUSES:
            app_record.status = ApplicationStatus.SKIPPED.value
            job = db.get(JobOpportunity, app_record.job_id)
            if job is not None:
                job.status = ApplicationStatus.SKIPPED.value

    _refresh_batch_status(batch)
    db.commit()
    db.refresh(batch)
    log_audit_event(
        db,
        actor=actor,
        action="pdf_lead_skipped",
        entity_type="pdf_lead_item",
        entity_id=str(item.id),
    )
    return batch


def send_batch_pending_applications(
    db: Session,
    batch_id: int,
    actor: str,
    http_client: Optional[httpx.Client] = None,
    mx_checker=None,
) -> PdfLeadBatch:
    """Approve and send all eligible pending drafted applications inside a PDF lead batch."""
    batch = db.get(PdfLeadBatch, batch_id)
    if batch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="PDF lead batch not found.")

    items: List[PdfLeadItem] = list(
        db.scalars(select(PdfLeadItem).where(PdfLeadItem.batch_id == batch_id).order_by(PdfLeadItem.id.asc())).all()
    )
    for item in items:
        if not item.application_id or item.outcome not in {"drafted", "failed"}:
            continue
        if item.eligibility_status != "eligible":
            continue
        app_record = db.get(Application, item.application_id)
        if app_record is None or app_record.status in SENT_ACTIVE_STATUSES:
            continue
        _send_lead_item_record(
            db,
            batch,
            item,
            app_record,
            actor=actor,
            http_client=http_client,
            mx_checker=mx_checker,
        )

    _refresh_batch_status(batch)
    db.commit()
    db.refresh(batch)
    return batch
