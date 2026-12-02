from datetime import datetime, time, timezone
from typing import List

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database.session import get_db
from app.models.application import Application
from app.models.audit_log import AuditLog
from app.models.enums import ApplicationStatus
from app.models.job import JobOpportunity
from app.models.oauth_token import OAuthToken
from app.models.profile import CandidateProfile
from app.schemas.common import AuditLogResponse, OverviewMetricsResponse
from app.services.auth_service import get_current_owner

router = APIRouter(prefix="/api", tags=["dashboard"])


@router.get("/dashboard/overview", response_model=OverviewMetricsResponse)
def get_overview(
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    """Return real-time overview metrics derived strictly from database records."""
    total_jobs = db.scalar(select(func.count(JobOpportunity.id))) or 0
    relevant_jobs = (
        db.scalar(
            select(func.count(JobOpportunity.id)).where(
                JobOpportunity.relevance_score.is_not(None),
                JobOpportunity.relevance_score >= 60,
            )
        )
        or 0
    )
    pending_approvals = (
        db.scalar(
            select(func.count(Application.id)).where(
                Application.status == ApplicationStatus.PENDING_APPROVAL.value
            )
        )
        or 0
    )

    sent_statuses = [
        ApplicationStatus.SENT.value,
        ApplicationStatus.REPLIED.value,
        ApplicationStatus.INTERVIEW_SCHEDULED.value,
        ApplicationStatus.REJECTED.value,
        ApplicationStatus.NO_RESPONSE.value,
    ]
    applications_sent = (
        db.scalar(
            select(func.count(Application.id)).where(Application.status.in_(sent_statuses))
        )
        or 0
    )
    interview_invitations = (
        db.scalar(
            select(func.count(Application.id)).where(
                Application.status == ApplicationStatus.INTERVIEW_SCHEDULED.value
            )
        )
        or 0
    )
    replied_count = (
        db.scalar(
            select(func.count(Application.id)).where(
                Application.status.in_(
                    [
                        ApplicationStatus.REPLIED.value,
                        ApplicationStatus.INTERVIEW_SCHEDULED.value,
                        ApplicationStatus.REJECTED.value,
                    ]
                )
            )
        )
        or 0
    )
    response_rate = round((replied_count / applications_sent) * 100, 1) if applications_sent else 0.0

    today_start = datetime.combine(datetime.now(timezone.utc).date(), time.min, tzinfo=timezone.utc)
    sent_today = (
        db.scalar(
            select(func.count(Application.id)).where(
                Application.sent_at.is_not(None),
                Application.sent_at >= today_start,
            )
        )
        or 0
    )

    profile = db.scalar(select(CandidateProfile).limit(1))
    daily_limit = profile.daily_send_limit if profile else settings.daily_send_limit
    gmail_connected = (
        db.scalar(select(OAuthToken.id).where(OAuthToken.provider == "gmail").limit(1)) is not None
    )

    recent_logs = db.scalars(
        select(AuditLog).order_by(AuditLog.created_at.desc()).limit(10)
    ).all()

    return OverviewMetricsResponse(
        total_jobs_discovered=total_jobs,
        relevant_jobs=relevant_jobs,
        pending_approvals=pending_approvals,
        applications_sent=applications_sent,
        interview_invitations=interview_invitations,
        response_rate=response_rate,
        sent_today=sent_today,
        daily_send_limit=daily_limit,
        gmail_connected=gmail_connected,
        gmail_send_enabled=settings.gmail_send_enabled,
        recent_audit_logs=[AuditLogResponse.model_validate(item) for item in recent_logs],
    )


@router.get("/audit-logs", response_model=List[AuditLogResponse])
def list_audit_logs(current_owner: str = Depends(get_current_owner), db: Session = Depends(get_db)):
    """List recent security and application audit logs."""
    return db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(50)).all()
