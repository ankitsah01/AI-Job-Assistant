from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.seed import seed_initial_data
from app.database.session import get_db
from app.models.profile import CandidateProfile
from app.schemas.common import ProfileResponse, ProfileUpdateRequest
from app.services.audit_service import log_audit_event
from app.services.auth_service import get_current_owner

router = APIRouter(prefix="/api/profile", tags=["profile"])


@router.get("", response_model=ProfileResponse)
def get_profile(
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    """Fetch candidate profile (auto-seeds editable initial profile if none exists)."""
    profile = db.scalar(select(CandidateProfile).limit(1))
    if profile is None:
        profile = seed_initial_data(db)
    return profile


@router.put("", response_model=ProfileResponse)
def update_profile(
    payload: ProfileUpdateRequest,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    """Update candidate profile, preferences, and safety limits."""
    if payload.min_salary_inr > payload.max_salary_inr:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Minimum salary cannot exceed maximum salary.",
        )

    profile = db.scalar(select(CandidateProfile).limit(1))
    if profile is None:
        profile = seed_initial_data(db)

    profile.full_name = payload.full_name
    profile.email = str(payload.email)
    profile.phone = payload.phone
    profile.location = payload.location
    profile.education = payload.education
    profile.experience = [item.model_dump() for item in payload.experience]
    profile.projects = [item.model_dump() for item in payload.projects]
    profile.skills = [s.strip() for s in payload.skills if s.strip()]
    profile.github_url = payload.github_url
    profile.portfolio_url = payload.portfolio_url
    profile.linkedin_url = payload.linkedin_url
    profile.target_roles = [r.strip() for r in payload.target_roles if r.strip()]
    profile.preferred_locations = [loc.strip() for loc in payload.preferred_locations if loc.strip()]
    profile.experience_preference = payload.experience_preference
    profile.min_salary_inr = payload.min_salary_inr
    profile.max_salary_inr = payload.max_salary_inr
    profile.salary_negotiable = payload.salary_negotiable
    profile.work_modes = [m.strip() for m in payload.work_modes if m.strip()]
    profile.daily_send_limit = payload.daily_send_limit
    profile.company_cooldown_days = payload.company_cooldown_days

    db.commit()
    db.refresh(profile)

    log_audit_event(
        db,
        actor=current_owner,
        action="profile_updated",
        entity_type="candidate_profile",
        entity_id=str(profile.id),
    )
    return profile
