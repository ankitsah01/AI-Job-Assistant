import asyncio
import hashlib
import re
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
from app.resume.service import extract_rich_lead_pdf, extract_sheet_rows_from_pdf, get_resume_bytes
from app.services.approval_service import SENT_ACTIVE_STATUSES, approve_application
from app.services.audit_service import log_audit_event

DATE_TOKEN_RE = re.compile(r"^\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}$")
SENIOR_TITLE_RE = re.compile(
    r"\b(senior|sr\.?|staff|principal|director|vp|vice president|head of|manager|lead|"
    r"architect|distinguished|chief|iii|iv|l4|l5|3-5|3\s*-\s*5|4-8|5-7|7\+|7\s+to\s+10)\b",
    re.I,
)
JUNIOR_HINT_RE = re.compile(
    r"\b(intern|internship|fresher|new grad|associate|early career|entry[- ]level|junior|jr\.?|sde\s*1|sde\s*i)\b",
    re.I,
)
UNRELATED_ROLE_RE = re.compile(
    r"\b(sap|salesforce|workday|servicenow|boomi|abap|embedded|asic|fpga|rtl|verilog|pcb|"
    r"aerodynamics|rotordynamics|thermal|mechanical|audit|tax|payroll|accountant|telecaller|"
    r"recruiter|counsel|legal|nurse|clinical|presenter|actor|video editor|qa\b|sdet|"
    r"test engineer|technical support|customer support|product manager|program manager|"
    r"scrum master|sales|marketing|hrbp|talent acquisition|c\+\+|golang|rust|\.net|ios|swift|"
    r"android|kotlin|flutter|ruby|mainframe|aem|sitecore)\b",
    re.I,
)
UNRELATED_DOMAIN_RE = re.compile(
    r"\b(finance & accounting|sales & marketing|hr & talent|risk & compliance|hardware & core|design)\b",
    re.I,
)
TARGET_KEYWORDS = [
    "software engineer",
    "software developer",
    "full stack",
    "fullstack",
    "full-stack",
    "backend",
    "java",
    "spring boot",
    "python",
    "fastapi",
    "react",
    "node",
    "ai engineer",
    "ai agent",
    "agentic",
    "ml",
    "automation",
    "sde",
    "developer",
]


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


DOMAIN_SUFFIX_RE = re.compile(
    r"\b(Software engineering|Data & AI|Cloud,\s*DevOps\s*&\s*security|Sales\s*&\s*marketing|"
    r"Product\s*&\s*project management|Customer success\s*&\s*operations|Finance\s*&\s*accounting|"
    r"Hardware\s*&\s*core engineering|Design|HR\s*&\s*talent|Consulting|Risk\s*&\s*compliance|"
    r"Internships\s*&\s*freshers|Other roles)\b",
    re.I,
)
APPLY_DATE_TAIL_RE = re.compile(
    r"\s+Apply(?:\s*→|\s*->)?(?:\s+\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})?\s*$",
    re.I,
)


def _split_single_line_job(text: str) -> tuple[str, str, str]:
    """Parse single-line row like 'Rubrik Software Engineer - Winter Intern Software engineering Apply -> 21 Nov 2026'."""
    cleaned = APPLY_DATE_TAIL_RE.sub("", text).strip()
    domain = ""
    dom_match = DOMAIN_SUFFIX_RE.search(cleaned)
    if dom_match:
        domain = dom_match.group(1).strip()
        cleaned = cleaned[: dom_match.start()].strip()
    parts = cleaned.split(None, 1)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip(), domain
    return cleaned, "Software Engineer", domain


def _build_leads_from_sheet_rows(
    sheet_rows: List[Dict[str, Any]],
    profile_ctx: Dict[str, Any],
    max_leads: int = 25,
) -> List[ExtractedPdfLead]:
    """Convert structured job-sheet rows into profile-filtered ExtractedPdfLead items."""
    parsed: List[tuple[int, ExtractedPdfLead]] = []
    profile_skills = [str(s).lower() for s in (profile_ctx.get("skills") or []) if len(str(s)) > 2]
    global_fallback_url = next(
        (r.get("fallback_portal_url") for r in sheet_rows if r.get("fallback_portal_url")),
        None,
    )

    for row in sheet_rows:
        raw_text = str(row.get("raw_text") or "")
        cols = [
            c.strip()
            for c in row.get("cols", [])
            if c.strip()
            and not c.strip().lower().startswith("apply")
            and not DATE_TOKEN_RE.match(c.strip())
        ]
        email = row.get("email")
        url = row.get("url") or (
            global_fallback_url if "apply" in raw_text.lower() else None
        )
        if not email and not url:
            continue

        joined_lower = " ".join(cols).lower()
        if "company" in joined_lower and "role" in joined_lower and "domain" in joined_lower:
            continue
        if (
            "irisjobs.live" in joined_lower
            or "curated by iris" in joined_lower
            or "bengaluru jobs, by domain" in joined_lower
        ):
            continue

        if len(cols) >= 2:
            company_name = cols[0]
            job_title = cols[1]
            domain = cols[2] if len(cols) > 2 else ""
        elif len(cols) == 1:
            if not email and not APPLY_DATE_TAIL_RE.search(raw_text) and not DOMAIN_SUFFIX_RE.search(raw_text):
                continue
            company_name, job_title, domain = _split_single_line_job(cols[0])
        elif email:
            company_name = email.split("@", 1)[1].split(".", 1)[0].title()
            job_title = "Software Engineer"
            domain = ""
        else:
            continue

        # If email exists directly, always keep it high priority
        if email:
            parsed.append(
                (
                    1000,
                    ExtractedPdfLead(
                        company_name=company_name,
                        hr_email=email,
                        apply_url=url,
                        job_title=job_title,
                        job_description=f"{job_title} at {company_name}" + (f" ({domain})" if domain else ""),
                    ),
                )
            )
            continue

        if domain and UNRELATED_DOMAIN_RE.search(domain):
            continue
        if UNRELATED_ROLE_RE.search(job_title):
            continue
        if SENIOR_TITLE_RE.search(job_title) and not JUNIOR_HINT_RE.search(job_title):
            continue

        title_lower = job_title.lower()
        score = 0
        if JUNIOR_HINT_RE.search(title_lower):
            score += 40
        for kw in TARGET_KEYWORDS:
            if kw in title_lower:
                score += 20
        for sk in profile_skills:
            if sk in title_lower:
                score += 15
        if score <= 0:
            continue

        parsed.append(
            (
                score,
                ExtractedPdfLead(
                    company_name=company_name,
                    hr_email=None,
                    apply_url=url,
                    job_title=job_title,
                    job_description=(
                        f"Role: {job_title} at {company_name}"
                        + (f" | Domain: {domain}" if domain else "")
                        + (f" | Apply URL: {url}" if url else "")
                    ),
                ),
            )
        )

    parsed.sort(key=lambda pair: pair[0], reverse=True)
    return [lead for _score, lead in parsed[:max_leads]]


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


async def _draft_lead_email(
    sem: asyncio.Semaphore,
    ai: AIProvider,
    profile_ctx: Dict[str, Any],
    lead: ExtractedPdfLead,
    company_name: str,
    job_title: str,
    analysis: JobAnalysisResult,
    description: str,
) -> Dict[str, Any]:
    async with sem:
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
        has_apply_url = bool(lead.apply_url and lead.apply_url.startswith(("http://", "https://")))

        if (not cleaned_email or verification_status == ContactVerificationStatus.UNKNOWN.value) and not has_apply_url:
            batch.failed_count += 1
            db.add(
                PdfLeadItem(
                    batch_id=batch.id,
                    company_name=company_name,
                    recruiter_name=lead.recruiter_name,
                    hr_email=lead.hr_email,
                    apply_url=lead.apply_url,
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

        email_ready = bool(cleaned_email and verification_status != ContactVerificationStatus.UNKNOWN.value)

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
                "cleaned_email": cleaned_email if email_ready else None,
                "verification_status": verification_status if email_ready else ContactVerificationStatus.UNKNOWN.value,
                "mx_valid": mx_valid if email_ready else None,
                "email_ready": email_ready,
            }
        )

    ai_results: List[Any] = [None] * len(ready_for_ai)
    if ready_for_ai:
        descriptions: List[str] = []
        batch_job_contexts: List[Dict[str, Any]] = []
        for entry in ready_for_ai:
            lead = entry["lead"]
            company_name = entry["company_name"]
            job_title = entry["job_title"]
            description = lead.job_description.strip() or f"Application for {job_title} at {company_name}."
            descriptions.append(description)
            batch_job_contexts.append(
                {
                    "company_name": company_name,
                    "job_title": job_title,
                    "description": description[:5000],
                    "required_skills": extract_skills_from_text(description),
                    "experience_requirement": None,
                    "location": None,
                    "work_mode": None,
                }
            )

        try:
            analyses = await ai.analyze_jobs_batch(profile_ctx, batch_job_contexts)
            if len(analyses) != len(ready_for_ai):
                raise RuntimeError("Batch AI analysis returned unexpected result count.")
        except Exception as exc:
            analyses = [exc] * len(ready_for_ai)

        sem = asyncio.Semaphore(2)
        draft_indices: List[int] = []
        draft_coros = []
        for idx, (entry, analysis_or_exc) in enumerate(zip(ready_for_ai, analyses)):
            if isinstance(analysis_or_exc, BaseException):
                ai_results[idx] = analysis_or_exc
                continue
            if entry["email_ready"]:
                draft_indices.append(idx)
                draft_coros.append(
                    _draft_lead_email(
                        sem=sem,
                        ai=ai,
                        profile_ctx=profile_ctx,
                        lead=entry["lead"],
                        company_name=entry["company_name"],
                        job_title=entry["job_title"],
                        analysis=analysis_or_exc,
                        description=descriptions[idx],
                    )
                )
            else:
                ai_results[idx] = {
                    "analysis": analysis_or_exc,
                    "draft": None,
                    "description": descriptions[idx],
                }

        if draft_coros:
            draft_results = await asyncio.gather(*draft_coros, return_exceptions=True)
            for idx, res in zip(draft_indices, draft_results):
                ai_results[idx] = res

    for entry, ai_res in zip(ready_for_ai, ai_results):
        lead = entry["lead"]
        company_name = entry["company_name"]
        job_title = entry["job_title"]
        norm_company = entry["norm_company"]
        norm_title = entry["norm_title"]
        cleaned_email = entry["cleaned_email"]
        verification_status = entry["verification_status"]
        mx_valid = entry["mx_valid"]
        email_ready = entry["email_ready"]

        if isinstance(ai_res, BaseException):
            detail_msg = str(ai_res.detail) if isinstance(ai_res, HTTPException) else str(ai_res)
            batch.failed_count += 1
            db.add(
                PdfLeadItem(
                    batch_id=batch.id,
                    company_name=company_name,
                    recruiter_name=lead.recruiter_name,
                    hr_email=cleaned_email,
                    apply_url=lead.apply_url,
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
        draft: Optional[EmailDraftResult] = ai_res["draft"]
        description: str = ai_res["description"]
        is_eligible = bool(analysis.should_apply and analysis.relevance_score >= 50)
        eligibility_status = "eligible" if is_eligible else "ineligible"

        if not email_ready:
            job_status = (
                ApplicationStatus.APPLY_VIA_URL.value
                if is_eligible
                else ApplicationStatus.SKIPPED.value
            )
            job = JobOpportunity(
                company_name=company_name,
                normalized_company=norm_company,
                job_title=job_title,
                normalized_job_title=norm_title,
                description=description,
                required_skills=extract_skills_from_text(description),
                job_url=lead.apply_url or f"pdf-upload://{batch.id}/{norm_company.replace(' ', '-')}",
                source_type="pdf_sheet",
                hr_email=None,
                contact_source=f"Uploaded Sheet: {batch.filename}",
                contact_verification_status=ContactVerificationStatus.UNKNOWN.value,
                mx_valid=None,
                status=job_status,
                relevance_score=analysis.relevance_score,
                matched_skills=analysis.matched_skills,
                missing_skills=analysis.missing_skills,
                experience_compatibility=analysis.experience_compatibility,
                location_compatibility=analysis.location_compatibility,
                ai_recommendation=analysis.recommendation,
            )
            db.add(job)
            db.flush()

            db.add(
                PdfLeadItem(
                    batch_id=batch.id,
                    company_name=company_name,
                    recruiter_name=lead.recruiter_name,
                    hr_email=None,
                    apply_url=lead.apply_url,
                    job_title=job_title,
                    job_description=lead.job_description,
                    additional_instructions=lead.additional_instructions,
                    job_id=job.id,
                    application_id=None,
                    relevance_score=analysis.relevance_score,
                    matched_skills=analysis.matched_skills,
                    missing_skills=analysis.missing_skills,
                    eligibility_status=eligibility_status,
                    eligibility_reason=analysis.recommendation,
                    outcome="apply_via_url" if is_eligible else "not_eligible",
                    detail=(
                        "Matched your profile! Sheet lists a portal link (no HR email) — use Apply Link to submit."
                        if is_eligible
                        else f"Not recommended ({analysis.relevance_score}/100): {analysis.recommendation}"
                    ),
                )
            )
            if not is_eligible:
                batch.skipped_count += 1
            continue

        assert draft is not None
        job = JobOpportunity(
            company_name=company_name,
            normalized_company=norm_company,
            job_title=job_title,
            normalized_job_title=norm_title,
            description=description,
            required_skills=extract_skills_from_text(description),
            job_url=lead.apply_url or f"pdf-upload://{batch.id}/{norm_company.replace(' ', '-')}",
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
            apply_url=lead.apply_url,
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
    """Parse an uploaded lead PDF or job sheet, filter to profile, evaluate eligibility, and draft/send."""
    max_bytes = settings.max_resume_size_mb * 1024 * 1024
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"PDF exceeds {settings.max_resume_size_mb} MB limit.",
        )
    if not content.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid file format. Only valid PDF files are accepted.",
        )

    sha256_hash = hashlib.sha256(content).hexdigest()
    profile_ctx = build_profile_context(db)

    sheet_rows = extract_sheet_rows_from_pdf(content)
    sheet_leads = (
        _build_leads_from_sheet_rows(sheet_rows, profile_ctx)
        if len(sheet_rows) >= 5
        else []
    )

    ai = provider or get_ai_provider()
    if sheet_leads:
        leads = sheet_leads
    else:
        extracted_text, sha256_hash = extract_rich_lead_pdf(content)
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
