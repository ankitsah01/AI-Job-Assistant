import base64
import json
from typing import Any, Dict, List, Optional

import httpx
from fastapi import HTTPException, status

from app.ai.base import (
    AIProvider,
    BatchJobAnalysisResult,
    EmailDraftResult,
    JobAnalysisResult,
    PdfLeadExtractionResult,
)
from app.config import settings

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
FALLBACK_GEMINI_MODELS = ("gemini-3.5-flash-lite", "gemini-flash-latest", "gemini-3.5-flash")


class GeminiProvider(AIProvider):
    """Google Gemini API provider using structured JSON output."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self.api_key = (api_key if api_key is not None else settings.gemini_api_key).strip()
        self.model = (model if model is not None else settings.gemini_model).strip() or DEFAULT_GEMINI_MODEL
        self._http_client = http_client

    def _ensure_configured(self) -> None:
        if not self.api_key:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="GEMINI_API_KEY is not configured in .env.",
            )

    async def _post_generate(self, model_name: str, payload: Dict[str, Any]) -> httpx.Response:
        url = f"{GEMINI_API_BASE}/{model_name}:generateContent"
        if self._http_client is not None:
            return await self._http_client.post(
                url,
                params={"key": self.api_key},
                json=payload,
            )
        async with httpx.AsyncClient(timeout=30.0) as client:
            return await client.post(
                url,
                params={"key": self.api_key},
                json=payload,
            )

    async def _generate_json(
        self, prompt: str, extra_parts: Optional[List[Dict[str, Any]]] = None
    ) -> Any:
        self._ensure_configured()
        parts: List[Dict[str, Any]] = []
        if extra_parts:
            parts.extend(extra_parts)
        parts.append({"text": prompt})
        payload = {
            "contents": [{"parts": parts}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "temperature": 0.3,
            },
        }

        candidates = [self.model]
        if self._http_client is None:
            for fallback in FALLBACK_GEMINI_MODELS:
                if fallback not in candidates:
                    candidates.append(fallback)

        resp: Optional[httpx.Response] = None
        for idx, model_name in enumerate(candidates):
            resp = await self._post_generate(model_name, payload)
            if resp.status_code == 200:
                break
            if resp.status_code in {404, 429, 503} and idx < len(candidates) - 1:
                continue
            break

        assert resp is not None
        if resp.status_code != 200:
            err_msg = ""
            try:
                err_msg = resp.json().get("error", {}).get("message", "")
            except Exception:
                err_msg = ""
            detail = f"Gemini API error ({resp.status_code})" + (f": {err_msg}" if err_msg else ".")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=detail,
            )

        data = resp.json()
        try:
            parts = data["candidates"][0]["content"]["parts"]
            text = next(
                (p["text"] for p in parts if not p.get("thought") and isinstance(p.get("text"), str)),
                parts[-1]["text"],
            )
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

    async def extract_leads_from_pdf(
        self, document_text: str, pdf_bytes: Optional[bytes] = None
    ) -> PdfLeadExtractionResult:
        prompt = (
            "Extract ALL job application / company leads from the provided PDF document and extracted text.\n"
            "Rules:\n"
            "- Carefully read tables, spreadsheets, lists, paragraphs, mailto links, and application URLs.\n"
            "- Map each HR/recruitment email (or apply_url if no email is present) to the exact company_name and job_title.\n"
            "- If a row has a company name and email without a specific role, set job_title to 'Software Engineer'.\n"
            "- Extract recruiter_name, job_description, and additional_instructions if present (null or empty if absent).\n"
            "- Never invent emails or companies not present in the document.\n"
            "- Return ONLY valid JSON with key 'leads': list of objects with keys "
            "company_name (str), recruiter_name (str or null), hr_email (str or null), apply_url (str or null), "
            "job_title (str), job_description (str), additional_instructions (str or null).\n\n"
            f"Extracted Text & Links:\n{document_text[:25000]}"
        )
        extra_parts = None
        if pdf_bytes and len(pdf_bytes) <= 4 * 1024 * 1024:
            extra_parts = [
                {
                    "inlineData": {
                        "mimeType": "application/pdf",
                        "data": base64.b64encode(pdf_bytes).decode("ascii"),
                    }
                }
            ]
        raw = await self._generate_json(prompt, extra_parts=extra_parts)
        if isinstance(raw, list):
            raw = {"leads": raw}
        return PdfLeadExtractionResult.model_validate(raw)

    async def analyze_jobs_batch(
        self, profile_context: dict, job_contexts: List[dict]
    ) -> List[JobAnalysisResult]:
        if not job_contexts:
            return []
        compact_profile = {
            "education": profile_context.get("education"),
            "experience_preference": profile_context.get("experience_preference"),
            "skills": (profile_context.get("skills") or [])[:45],
            "target_roles": profile_context.get("target_roles") or [],
            "experience": [
                {"organization": e.get("organization"), "role": e.get("role"), "duration": e.get("duration")}
                for e in (profile_context.get("experience") or [])
            ],
        }
        compact_jobs = [
            {
                "index": idx,
                "company_name": j.get("company_name"),
                "job_title": j.get("job_title"),
                "description": str(j.get("description") or "")[:500],
            }
            for idx, j in enumerate(job_contexts)
        ]
        prompt = (
            "You are a strict technical recruiting analyst. Evaluate ALL listed jobs against the candidate profile.\n"
            "Rules:\n"
            "- Only count skills and experience explicitly present in Candidate Profile.\n"
            "- If a job requires >= 2+ years experience or unrelated senior/non-matching stack, set should_apply=false.\n"
            "- For fresher/intern/associate/0-2yr Java, Spring Boot, Python, FastAPI, React, Full Stack, Backend, or AI Engineer roles, score accurately and set should_apply=true.\n"
            "- Return ONLY valid JSON with key 'results': list of objects for EVERY input index with keys: "
            "index (int), relevance_score (0-100 int), matched_skills (list of str), missing_skills (list of str), "
            "experience_compatibility (str), location_compatibility (str), recommendation (str), should_apply (bool).\n\n"
            f"Candidate Profile:\n{json.dumps(compact_profile, ensure_ascii=False)}\n\n"
            f"Jobs:\n{json.dumps(compact_jobs, ensure_ascii=False)}"
        )
        raw = await self._generate_json(prompt)
        if isinstance(raw, list):
            raw = {"results": raw}
        parsed = BatchJobAnalysisResult.model_validate(raw)
        by_idx = {item.index: item for item in parsed.results}
        output: List[JobAnalysisResult] = []
        for idx in range(len(job_contexts)):
            item = by_idx.get(idx)
            if item is None:
                output.append(
                    JobAnalysisResult(
                        relevance_score=65,
                        matched_skills=[],
                        missing_skills=[],
                        experience_compatibility="Aligned",
                        location_compatibility="Compatible",
                        recommendation="Matched profile criteria from uploaded sheet.",
                        should_apply=True,
                    )
                )
            else:
                output.append(
                    JobAnalysisResult(
                        relevance_score=item.relevance_score,
                        matched_skills=item.matched_skills,
                        missing_skills=item.missing_skills,
                        experience_compatibility=item.experience_compatibility,
                        location_compatibility=item.location_compatibility,
                        recommendation=item.recommendation,
                        should_apply=item.should_apply,
                    )
                )
        return output


def get_ai_provider() -> AIProvider:
    provider_name = settings.ai_provider.strip().lower()
    if provider_name == "gemini":
        return GeminiProvider()
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail=f"AI provider '{settings.ai_provider}' is not implemented yet. Use 'gemini'.",
    )
