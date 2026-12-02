import json
from typing import Any, Dict, Optional

import httpx
from fastapi import HTTPException, status

from app.ai.base import AIProvider, EmailDraftResult, JobAnalysisResult, PdfLeadExtractionResult
from app.config import settings

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


class GeminiProvider(AIProvider):
    """Google Gemini API provider using structured JSON output."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self.api_key = (api_key if api_key is not None else settings.gemini_api_key).strip()
        self.model = (model if model is not None else settings.gemini_model).strip() or "gemini-2.5-flash"
        self._http_client = http_client

    def _ensure_configured(self) -> None:
        if not self.api_key:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="GEMINI_API_KEY is not configured in .env.",
            )

    async def _generate_json(self, prompt: str) -> Dict[str, Any]:
        self._ensure_configured()
        url = f"{GEMINI_API_BASE}/{self.model}:generateContent"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "temperature": 0.3,
            },
        }

        if self._http_client is not None:
            resp = await self._http_client.post(
                url,
                params={"key": self.api_key},
                json=payload,
            )
        else:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(
                    url,
                    params={"key": self.api_key},
                    json=payload,
                )

        if resp.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Gemini API error ({resp.status_code}).",
            )

        data = resp.json()
        try:
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(text)
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Gemini returned invalid structured JSON.",
            ) from exc

    async def analyze_job(self, profile_context: dict, job_context: dict) -> JobAnalysisResult:
        prompt = (
            "You are a strict technical recruiting analyst. Evaluate the candidate against the job.\n"
            "Rules:\n"
            "- Only count skills and experience explicitly present in the candidate profile/resume.\n"
            "- If the job requires >= 2+ years experience or essential qualifications the candidate lacks, set should_apply=false.\n"
            "- Return ONLY valid JSON with keys: relevance_score (0-100 int), matched_skills (list of str), "
            "missing_skills (list of str), experience_compatibility (str), location_compatibility (str), "
            "recommendation (str), should_apply (bool).\n\n"
            f"Candidate Context:\n{json.dumps(profile_context, ensure_ascii=False)}\n\n"
            f"Job Context:\n{json.dumps(job_context, ensure_ascii=False)}"
        )
        raw = await self._generate_json(prompt)
        return JobAnalysisResult.model_validate(raw)

    async def draft_email(
        self, profile_context: dict, job_context: dict, analysis: JobAnalysisResult
    ) -> EmailDraftResult:
        prompt = (
            "Write a natural, professional, persuasive, concise job application email.\n"
            "Strict accuracy rules:\n"
            "1. Mention the exact company_name and job_title.\n"
            "2. If recruiter_name is provided in Job Context, greet them by name (e.g. 'Dear <name>,'); otherwise use 'Dear Hiring Team,'.\n"
            "3. Follow any additional_instructions in Job Context when accurate and safe.\n"
            "4. Reference ONLY skills, experience (e.g. DRDO ISSA internship, Madhav Immigration Pvt. Ltd., Global Factory 365), "
            "and projects (e.g. Bharat AI Wealth, AI Knowledge Assistant) actually present in Candidate Context.\n"
            "5. NEVER invent metrics, certifications, years of experience, or unverified skills.\n"
            "6. Include candidate Phone, GitHub, Portfolio, and LinkedIn links in the sign-off when provided.\n"
            "7. Return ONLY valid JSON with keys: subject (str), body (str), highlighted_skills (list of str), "
            "referenced_experience (list of str).\n\n"
            f"Candidate Context:\n{json.dumps(profile_context, ensure_ascii=False)}\n\n"
            f"Job Context:\n{json.dumps(job_context, ensure_ascii=False)}\n\n"
            f"Analysis:\n{analysis.model_dump_json()}"
        )
        raw = await self._generate_json(prompt)
        return EmailDraftResult.model_validate(raw)

    async def extract_leads_from_pdf(self, document_text: str) -> PdfLeadExtractionResult:
        prompt = (
            "Extract ALL job application leads from the following document text.\n"
            "Rules:\n"
            "- Carefully map each email address to the exact company_name and job_title it belongs to.\n"
            "- Extract recruiter_name, job_description, and additional_instructions if present (null or empty if absent).\n"
            "- Never invent emails, companies, or job details not present in the document.\n"
            "- Return ONLY valid JSON with key 'leads': list of objects with keys "
            "company_name (str), recruiter_name (str or null), hr_email (str or null), "
            "job_title (str), job_description (str), additional_instructions (str or null).\n\n"
            f"Document Text:\n{document_text[:15000]}"
        )
        raw = await self._generate_json(prompt)
        return PdfLeadExtractionResult.model_validate(raw)


def get_ai_provider() -> AIProvider:
    provider_name = settings.ai_provider.strip().lower()
    if provider_name == "gemini":
        return GeminiProvider()
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail=f"AI provider '{settings.ai_provider}' is not implemented yet. Use 'gemini'.",
    )
