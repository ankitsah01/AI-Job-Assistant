from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.session import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class GmailMessage(Base):
    """Scanned Gmail message log to prevent duplicate processing and classify HR threads."""

    __tablename__ = "gmail_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    gmail_message_id: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    gmail_thread_id: Mapped[Optional[str]] = mapped_column(String(255), index=True, nullable=True)
    sender: Mapped[str] = mapped_column(String(300), nullable=False)
    subject: Mapped[str] = mapped_column(String(500), nullable=False)
    snippet: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    body_preview: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    classification: Mapped[str] = mapped_column(String(50), default="other", nullable=False)

    extracted_company: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    extracted_role: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    extracted_hr_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    received_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
