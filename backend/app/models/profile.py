from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import Boolean, DateTime, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.session import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class CandidateProfile(Base):
    """Editable candidate profile, initialized with Ankit Raj's details."""

    __tablename__ = "candidate_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str] = mapped_column(String(50), nullable=False)
    location: Mapped[str] = mapped_column(String(200), nullable=False)
    education: Mapped[str] = mapped_column(Text, nullable=False)
    experience: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    projects: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    skills: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)

    github_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    portfolio_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    linkedin_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)

    target_roles: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    preferred_locations: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    experience_preference: Mapped[str] = mapped_column(String(100), default="Fresher / 0-1 year", nullable=False)
    min_salary_inr: Mapped[int] = mapped_column(Integer, default=30000, nullable=False)
    max_salary_inr: Mapped[int] = mapped_column(Integer, default=100000, nullable=False)
    salary_negotiable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    work_modes: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)

    daily_send_limit: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    company_cooldown_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    primary_source_of_truth: Mapped[str] = mapped_column(String(50), default="profile", nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )
