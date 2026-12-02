import hashlib
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import fitz  # PyMuPDF
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.jobs.verification import extract_emails_from_text, extract_skills_from_text
from app.models.profile import CandidateProfile
from app.models.resume import ResumeFile, ResumeVersion
from app.services.audit_service import log_audit_event


def validate_and_parse_pdf(content: bytes) -> Tuple[str, str]:
    """Verify PDF magic bytes, size limit, and extract text via PyMuPDF."""
    max_bytes = settings.max_resume_size_mb * 1024 * 1024
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Resume exceeds {settings.max_resume_size_mb} MB limit.",
        )
    if not content.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid file format. Only valid PDF files are accepted.",
        )

    try:
        with fitz.open(stream=content, filetype="pdf") as doc:
            if doc.page_count < 1:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Uploaded PDF has no pages.",
                )
            pages_text = [page.get_text("text") for page in doc]
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to parse PDF resume content.",
        ) from exc

    extracted_text = "\n".join(pages_text).strip()
    sha256_hash = hashlib.sha256(content).hexdigest()
    return extracted_text, sha256_hash


def extract_rich_lead_pdf(content: bytes) -> Tuple[str, str]:
    """Validate a lead PDF and extract sorted text, tables, and mailto/http link annotations."""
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

    sections = []
    link_emails = []
    try:
        with fitz.open(stream=content, filetype="pdf") as doc:
            if doc.page_count < 1:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Uploaded PDF has no pages.",
                )
            for page_idx, page in enumerate(doc, start=1):
                page_parts = []
                try:
                    tables = page.find_tables()
                    for tbl in tables.tables:
                        rows = tbl.extract()
                        for row in rows:
                            cells = [str(c or "").replace("\n", " ").strip() for c in row]
                            if any(cells):
                                page_parts.append(" | ".join(cells))
                except Exception:
                    pass

                sorted_text = page.get_text("text", sort=True).strip()
                if sorted_text:
                    page_parts.append(sorted_text)

                for link in page.get_links():
                    uri = str(link.get("uri") or "").strip()
                    if uri.lower().startswith("mailto:"):
                        addr = uri[7:].split("?", 1)[0].strip()
                        if addr and addr not in link_emails:
                            link_emails.append(addr)

                if page_parts:
                    sections.append(f"--- Page {page_idx} ---\n" + "\n".join(page_parts))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to parse PDF content.",
        ) from exc

    if link_emails:
        sections.append("--- Extracted Mailto Links ---\n" + "\n".join(link_emails))

    sha256_hash = hashlib.sha256(content).hexdigest()
    return "\n\n".join(sections).strip(), sha256_hash


def extract_sheet_rows_from_pdf(content: bytes) -> List[Dict[str, Any]]:
    """Extract column-separated table/sheet rows with matched mailto/https links from a PDF."""
    rows_out: List[Dict[str, Any]] = []
    try:
        with fitz.open(stream=content, filetype="pdf") as doc:
            for page in doc:
                page_links = []
                for link in page.get_links():
                    uri = str(link.get("uri") or "").strip()
                    rect = link.get("from")
                    if uri and rect is not None:
                        y_mid = (rect.y0 + rect.y1) / 2.0
                        page_links.append((y_mid, uri))

                text_dict = page.get_text("dict")
                raw_lines: List[Tuple[float, List[Tuple[float, str]]]] = []
                for block in text_dict.get("blocks", []):
                    if block.get("type") != 0:
                        continue
                    for line in block.get("lines", []):
                        bbox = line.get("bbox") or (0, 0, 0, 0)
                        y_mid = (bbox[1] + bbox[3]) / 2.0
                        spans_text = "".join(
                            str(s.get("text") or "") for s in line.get("spans", [])
                        ).strip()
                        if not spans_text:
                            continue
                        # Group segments that sit on the same horizontal row (±3.5pt)
                        placed = False
                        for row_y, segments in raw_lines:
                            if abs(row_y - y_mid) <= 3.5:
                                segments.append((bbox[0], spans_text))
                                placed = True
                                break
                        if not placed:
                            raw_lines.append((y_mid, [(bbox[0], spans_text)]))

                raw_lines.sort(key=lambda item: item[0])
                for row_y, segments in raw_lines:
                    segments.sort(key=lambda s: s[0])
                    cols: List[str] = []
                    for _x, seg_text in segments:
                        cols.append(seg_text)
                    joined = " | ".join(cols)

                    matched_mailto: Optional[str] = None
                    matched_url: Optional[str] = None
                    for ly, uri in page_links:
                        if abs(ly - row_y) <= 4.0:
                            if uri.lower().startswith("mailto:") and not matched_mailto:
                                matched_mailto = uri[7:].split("?", 1)[0].strip().lower()
                            elif uri.lower().startswith(("http://", "https://")) and not matched_url:
                                # Ignore generic footer/banner links unless row has Apply/job context
                                matched_url = uri

                    emails_in_row = extract_emails_from_text(joined)
                    email = matched_mailto or (emails_in_row[0] if emails_in_row else None)
                    rows_out.append(
                        {
                            "cols": cols,
                            "raw_text": joined,
                            "email": email,
                            "url": matched_url,
                        }
                    )
    except Exception:
        return []
    return rows_out


def create_resume_version(
    db: Session,
    actor: str,
    original_filename: str,
    content: bytes,
    version_name: str,
    category: str = "general",
    is_default: bool = False,
) -> ResumeVersion:
    extracted_text, sha256_hash = validate_and_parse_pdf(content)
    extracted_skills = extract_skills_from_text(extracted_text)
    extracted_emails = extract_emails_from_text(extracted_text)

    stored_filename = f"{uuid.uuid4().hex}.pdf"
    dest_path = settings.resumes_dir / stored_filename
    dest_path.write_bytes(content)

    has_existing = db.scalar(select(ResumeVersion.id).limit(1)) is not None
    should_be_default = is_default or not has_existing

    if should_be_default:
        for existing in db.scalars(select(ResumeVersion).where(ResumeVersion.is_default.is_(True))).all():
            existing.is_default = False

    record = ResumeVersion(
        version_name=version_name.strip()[:150] or Path(original_filename).stem[:150],
        category=category.strip().lower()[:100] or "general",
        original_filename=Path(original_filename).name[:255] or "resume.pdf",
        stored_filename=stored_filename,
        file_size_bytes=len(content),
        sha256_hash=sha256_hash,
        is_default=should_be_default,
        extracted_text=extracted_text,
        extracted_skills=extracted_skills,
        extracted_profile={
            "skills": extracted_skills,
            "emails": extracted_emails,
            "character_count": len(extracted_text),
        },
    )
    db.add(record)
    db.flush()
    db.add(ResumeFile(resume_id=record.id, content=content))

    if should_be_default:
        profile = db.scalar(select(CandidateProfile).limit(1))
        if profile is not None:
            profile.primary_source_of_truth = "resume"

    db.commit()
    db.refresh(record)

    log_audit_event(
        db,
        actor=actor,
        action="resume_uploaded",
        entity_type="resume",
        entity_id=str(record.id),
        details={"version_name": record.version_name, "is_default": record.is_default},
    )
    return record


def set_default_resume(db: Session, resume_id: int, actor: str) -> ResumeVersion:
    target = db.get(ResumeVersion, resume_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found.")

    for existing in db.scalars(select(ResumeVersion).where(ResumeVersion.is_default.is_(True))).all():
        existing.is_default = False

    target.is_default = True
    profile = db.scalar(select(CandidateProfile).limit(1))
    if profile is not None:
        profile.primary_source_of_truth = "resume"

    db.commit()
    db.refresh(target)
    log_audit_event(
        db,
        actor=actor,
        action="resume_set_default",
        entity_type="resume",
        entity_id=str(target.id),
    )
    return target


def get_resume_file_path(resume: ResumeVersion) -> Path:
    path = (settings.resumes_dir / resume.stored_filename).resolve()
    resumes_root = settings.resumes_dir.resolve()
    if resumes_root not in path.parents:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid resume path.")
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume PDF missing on disk.")
    return path


def get_resume_bytes(resume: ResumeVersion, db: Optional[Session] = None) -> bytes:
    """Return PDF bytes from local storage or fall back to DB-stored bytes."""
    path = (settings.resumes_dir / resume.stored_filename).resolve()
    resumes_root = settings.resumes_dir.resolve()
    if resumes_root not in path.parents:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid resume path.")
    if path.exists():
        return path.read_bytes()
    if db is not None:
        stored = db.get(ResumeFile, resume.id)
        if stored is not None and stored.content:
            return stored.content
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume PDF missing from storage.")
