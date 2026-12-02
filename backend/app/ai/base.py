from abc import ABC, abstractmethod
from typing import List, Optional

from pydantic import BaseModel, Field


class JobAnalysisResult(BaseModel):
    """Structured AI job evaluation output (Phase 4)."""

    relevance_score: int = Field(ge=0, le=100)
    matched_skills: List[str] = Field(default_factory=list)
    missing_skills: List[str] = Field(default_factory=list)
    experience_compatibility: str
    location_compatibility: str
    recommendation: str
    should_apply: bool


class EmailDraftResult(BaseModel):
    """Structured AI personalized email output (Phase 4)."""

    subject: str
    body: str
    highlighted_skills: List[str] = Field(default_factory=list)
    referenced_experience: List[str] = Field(default_factory=list)


class ExtractedPdfLead(BaseModel):
    """Single company application lead extracted from an uploaded PDF."""

    company_name: str
    recruiter_name: Optional[str] = None
    hr_email: Optional[str] = None
    job_title: str = "Software Engineer"
    job_description: str = ""
    additional_instructions: Optional[str] = None


class PdfLeadExtractionResult(BaseModel):
    """Structured extraction output for multi-company lead PDFs."""

    leads: List[ExtractedPdfLead] = Field(default_factory=list)


class AIProvider(ABC):
    """Abstract interface allowing Gemini initially and Claude/OpenAI later."""

    @abstractmethod
    async def analyze_job(self, profile_context: dict, job_context: dict) -> JobAnalysisResult:
        """Analyze job fit against candidate profile and resume."""

    @abstractmethod
    async def draft_email(
        self, profile_context: dict, job_context: dict, analysis: JobAnalysisResult
    ) -> EmailDraftResult:
        """Generate a personalized job application email strictly grounded in profile data."""

    async def extract_leads_from_pdf(self, document_text: str) -> PdfLeadExtractionResult:
        """Extract structured company, recruiter, email, and role records from PDF text."""
        raise NotImplementedError("extract_leads_from_pdf is not implemented for this provider.")
