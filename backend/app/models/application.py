from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.session import Base
from app.models.enums import ApplicationStatus, ContactVerificationStatus


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Application(Base):
    """Job application draft, tamper-proof approval hash, and sent tracker."""

    __tablename__ = "applications"
    __table_args__ = (
        UniqueConstraint("normalized_company", "normalized_job_title", name="uq_application_company_title"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("job_opportunities.id", ondelete="CASCADE"), unique=True, nullable=False)

    company_name: Mapped[str] = mapped_column(String(200), nullable=False)
    normalized_company: Mapped[str] = mapped_column(String(200), index=True, nullable=False)
    job_title: Mapped[str] = mapped_column(String(200), nullable=False)
    normalized_job_title: Mapped[str] = mapped_column(String(200), index=True, nullable=False)

    recipient_email: Mapped[str] = mapped_column(String(255), nullable=False)
    contact_verification_status: Mapped[str] = mapped_column(
        String(50), default=ContactVerificationStatus.UNKNOWN.value, nullable=False
    )

    email_subject: Mapped[str] = mapped_column(String(500), nullable=False)
    email_body: Mapped[str] = mapped_column(Text, nullable=False)
    resume_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("resume_versions.id", ondelete="SET NULL"), nullable=True
    )

    status: Mapped[str] = mapped_column(
        String(50), default=ApplicationStatus.PENDING_APPROVAL.value, index=True, nullable=False
    )

    # Tamper-proof approval fields
    approval_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(64), unique=True, nullable=True)

    # Gmail tracking fields
    gmail_message_id: Mapped[Optional[str]] = mapped_column(String(255), unique=True, nullable=True)
    gmail_thread_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )
