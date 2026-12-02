from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.session import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class PdfLeadBatch(Base):
    """Uploaded PDF batch containing one or more company job leads."""

    __tablename__ = "pdf_lead_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    mode: Mapped[str] = mapped_column(String(30), default="review", nullable=False)
    resume_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("resume_versions.id", ondelete="SET NULL"), nullable=True
    )

    total_extracted: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    drafts_created: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sent_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skipped_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="completed", nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class PdfLeadItem(Base):
    """Individual company lead extracted from a PDF batch and its application outcome."""

    __tablename__ = "pdf_lead_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[int] = mapped_column(
        ForeignKey("pdf_lead_batches.id", ondelete="CASCADE"), index=True, nullable=False
    )

    company_name: Mapped[str] = mapped_column(String(200), nullable=False)
    recruiter_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    hr_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    apply_url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    job_title: Mapped[str] = mapped_column(String(200), nullable=False)
    job_description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    additional_instructions: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    job_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("job_opportunities.id", ondelete="SET NULL"), nullable=True
    )
    application_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("applications.id", ondelete="SET NULL"), nullable=True
    )

    relevance_score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    matched_skills: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    missing_skills: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    eligibility_status: Mapped[str] = mapped_column(String(50), default="pending", nullable=False)
    eligibility_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    outcome: Mapped[str] = mapped_column(String(50), nullable=False)
    detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
