from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import Boolean, DateTime, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.session import Base
from app.models.enums import ApplicationStatus, ContactVerificationStatus


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class JobOpportunity(Base):
    """Discovered job posting and its AI matching metadata."""

    __tablename__ = "job_opportunities"
    __table_args__ = (
        UniqueConstraint("normalized_company", "normalized_job_title", name="uq_job_company_title"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_name: Mapped[str] = mapped_column(String(200), nullable=False)
    normalized_company: Mapped[str] = mapped_column(String(200), index=True, nullable=False)
    job_title: Mapped[str] = mapped_column(String(200), nullable=False)
    normalized_job_title: Mapped[str] = mapped_column(String(200), index=True, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    required_skills: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    experience_requirement: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    location: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    work_mode: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    salary_text: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    job_url: Mapped[str] = mapped_column(String(1000), nullable=False)

    source_type: Mapped[str] = mapped_column(String(50), nullable=False)
    source_external_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    hr_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    contact_source: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    contact_verification_status: Mapped[str] = mapped_column(
        String(50), default=ContactVerificationStatus.UNKNOWN.value, nullable=False
    )
    mx_valid: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)

    status: Mapped[str] = mapped_column(
        String(50), default=ApplicationStatus.DISCOVERED.value, index=True, nullable=False
    )

    relevance_score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    matched_skills: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    missing_skills: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    experience_compatibility: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    location_compatibility: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    ai_recommendation: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )
