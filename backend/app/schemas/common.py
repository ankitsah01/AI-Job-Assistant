from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1)


class AuthUserResponse(BaseModel):
    email: EmailStr
    authenticated: bool = True


class ExperienceItem(BaseModel):
    organization: str
    role: str
    duration: str
    highlights: List[str] = Field(default_factory=list)


class ProjectItem(BaseModel):
    name: str
    description: str
    url: Optional[str] = None


class ProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    email: EmailStr
    phone: str
    location: str
    education: str
    experience: List[Dict[str, Any]]
    projects: List[Dict[str, Any]]
    skills: List[str]
    github_url: Optional[str] = None
    portfolio_url: Optional[str] = None
    linkedin_url: Optional[str] = None
    target_roles: List[str]
    preferred_locations: List[str]
    experience_preference: str
    min_salary_inr: int
    max_salary_inr: int
    salary_negotiable: bool
    work_modes: List[str]
    daily_send_limit: int
    company_cooldown_days: int
    primary_source_of_truth: str
    updated_at: datetime


class ProfileUpdateRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=150)
    email: EmailStr
    phone: str = Field(min_length=5, max_length=50)
    location: str = Field(min_length=1, max_length=200)
    education: str = Field(min_length=1)
    experience: List[ExperienceItem]
    projects: List[ProjectItem]
    skills: List[str]
    github_url: Optional[str] = None
    portfolio_url: Optional[str] = None
    linkedin_url: Optional[str] = None
    target_roles: List[str]
    preferred_locations: List[str]
    experience_preference: str
    min_salary_inr: int = Field(ge=0)
    max_salary_inr: int = Field(ge=0)
    salary_negotiable: bool
    work_modes: List[str]
    daily_send_limit: int = Field(ge=1, le=50)
    company_cooldown_days: int = Field(ge=1, le=180)


class AuditLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    actor: str
    action: str
    entity_type: str
    entity_id: Optional[str] = None
    details: Dict[str, Any]
    created_at: datetime


class OverviewMetricsResponse(BaseModel):
    total_jobs_discovered: int
    relevant_jobs: int
    pending_approvals: int
    applications_sent: int
    interview_invitations: int
    response_rate: float
    sent_today: int
    daily_send_limit: int
    gmail_connected: bool
    gmail_send_enabled: bool
    recent_audit_logs: List[AuditLogResponse] = Field(default_factory=list)


class EmailTemplateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    category: str
    subject_template: str
    body_template: str
    is_default: bool
    updated_at: datetime
