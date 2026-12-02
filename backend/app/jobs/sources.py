from dataclasses import dataclass
from html import unescape
import re
from typing import Any, Dict, List, Optional

import httpx

from app.config import settings
from app.jobs.verification import (
    extract_emails_from_text,
    extract_experience_requirement,
    extract_skills_from_text,
    infer_work_mode,
)

HTML_TAGS = re.compile(r"<[^>]+>")


def _strip_html(raw: str) -> str:
    return re.sub(r"\s+", " ", unescape(HTML_TAGS.sub(" ", raw or ""))).strip()


@dataclass
class DiscoveredJobItem:
    company_name: str
    job_title: str
    description: str
    required_skills: List[str]
    experience_requirement: Optional[str]
    location: Optional[str]
    work_mode: Optional[str]
    salary_text: Optional[str]
    job_url: str
    source_type: str
    source_external_id: Optional[str]
    hr_email: Optional[str]
    contact_source: Optional[str]
    official_posting_source: bool
    company_url: Optional[str] = None


def fetch_remotive_jobs(
    keywords: List[str],
    client: httpx.Client,
    limit: int = 20,
) -> List[DiscoveredJobItem]:
    query = " ".join(keywords[:3]) if keywords else "developer"
    resp = client.get(
        "https://remotive.com/api/remote-jobs",
        params={"search": query, "limit": limit},
    )
    if resp.status_code != 200:
        return []

    items: List[DiscoveredJobItem] = []
    for job in (resp.json().get("jobs") or [])[:limit]:
        desc = _strip_html(str(job.get("description", "")))
        emails = extract_emails_from_text(desc)
        loc = str(job.get("candidate_required_location") or "Remote")
        items.append(
            DiscoveredJobItem(
                company_name=str(job.get("company_name") or "Unknown Company"),
                job_title=str(job.get("title") or "Software Role"),
                description=desc[:8000],
                required_skills=extract_skills_from_text(desc),
                experience_requirement=extract_experience_requirement(desc),
                location=loc,
                work_mode="Remote",
                salary_text=job.get("salary") or None,
                job_url=str(job.get("url") or ""),
                source_type="remotive",
                source_external_id=str(job.get("id") or ""),
                hr_email=emails[0] if emails else None,
                contact_source=str(job.get("url")) if emails else None,
                official_posting_source=bool(emails),
            )
        )
    return items


def fetch_arbeitnow_jobs(
    keywords: List[str],
    client: httpx.Client,
    limit: int = 20,
) -> List[DiscoveredJobItem]:
    resp = client.get("https://www.arbeitnow.com/api/job-board-api")
    if resp.status_code != 200:
        return []

    kw_lower = [k.lower() for k in keywords if k.strip()]
    items: List[DiscoveredJobItem] = []
    for job in resp.json().get("data") or []:
        title = str(job.get("title") or "")
        desc = _strip_html(str(job.get("description") or ""))
        combined = f"{title} {desc}".lower()
        if kw_lower and not any(k in combined for k in kw_lower):
            continue

        emails = extract_emails_from_text(desc)
        loc = str(job.get("location") or "Remote")
        items.append(
            DiscoveredJobItem(
                company_name=str(job.get("company_name") or "Unknown Company"),
                job_title=title or "Software Role",
                description=desc[:8000],
                required_skills=extract_skills_from_text(desc),
                experience_requirement=extract_experience_requirement(desc),
                location=loc,
                work_mode="Remote" if job.get("remote") else infer_work_mode(desc, loc),
                salary_text=None,
                job_url=str(job.get("url") or ""),
                source_type="arbeitnow",
                source_external_id=str(job.get("slug") or ""),
                hr_email=emails[0] if emails else None,
                contact_source=str(job.get("url")) if emails else None,
                official_posting_source=bool(emails),
            )
        )
        if len(items) >= limit:
            break
    return items


def fetch_greenhouse_jobs(
    board_token: str,
    client: httpx.Client,
    limit: int = 25,
) -> List[DiscoveredJobItem]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs"
    resp = client.get(url, params={"content": "true"})
    if resp.status_code != 200:
        return []

    items: List[DiscoveredJobItem] = []
    for job in (resp.json().get("jobs") or [])[:limit]:
        desc = _strip_html(str(job.get("content") or ""))
        loc = str((job.get("location") or {}).get("name") or "")
        emails = extract_emails_from_text(desc)
        job_url = str(job.get("absolute_url") or "")
        items.append(
            DiscoveredJobItem(
                company_name=board_token.replace("-", " ").title(),
                job_title=str(job.get("title") or "Software Role"),
                description=desc[:8000],
                required_skills=extract_skills_from_text(desc),
                experience_requirement=extract_experience_requirement(desc),
                location=loc or None,
                work_mode=infer_work_mode(desc, loc),
                salary_text=None,
                job_url=job_url,
                source_type="greenhouse",
                source_external_id=str(job.get("id") or ""),
                hr_email=emails[0] if emails else None,
                contact_source=job_url if emails else None,
                official_posting_source=True,
                company_url=job_url,
            )
        )
    return items


def fetch_lever_jobs(
    company_slug: str,
    client: httpx.Client,
    limit: int = 25,
) -> List[DiscoveredJobItem]:
    url = f"https://api.lever.co/v0/postings/{company_slug}"
    resp = client.get(url, params={"mode": "json"})
    if resp.status_code != 200:
        return []

    items: List[DiscoveredJobItem] = []
    data = resp.json()
    if not isinstance(data, list):
        return []
    for job in data[:limit]:
        desc = _strip_html(str(job.get("descriptionPlain") or job.get("description") or ""))
        cats = job.get("categories") or {}
        loc = str(cats.get("location") or "")
        emails = extract_emails_from_text(desc)
        job_url = str(job.get("hostedUrl") or "")
        items.append(
            DiscoveredJobItem(
                company_name=company_slug.replace("-", " ").title(),
                job_title=str(job.get("text") or "Software Role"),
                description=desc[:8000],
                required_skills=extract_skills_from_text(desc),
                experience_requirement=extract_experience_requirement(desc),
                location=loc or None,
                work_mode=infer_work_mode(desc, loc),
                salary_text=None,
                job_url=job_url,
                source_type="lever",
                source_external_id=str(job.get("id") or ""),
                hr_email=emails[0] if emails else None,
                contact_source=job_url if emails else None,
                official_posting_source=True,
                company_url=job_url,
            )
        )
    return items


def fetch_ashby_jobs(
    board_name: str,
    client: httpx.Client,
    limit: int = 25,
) -> List[DiscoveredJobItem]:
    url = f"https://api.ashbyhq.com/posting-api/job-board/{board_name}"
    resp = client.get(url)
    if resp.status_code != 200:
        return []

    items: List[DiscoveredJobItem] = []
    for job in (resp.json().get("jobs") or [])[:limit]:
        desc = _strip_html(str(job.get("descriptionPlain") or job.get("descriptionHtml") or ""))
        loc = str(job.get("location") or "")
        emails = extract_emails_from_text(desc)
        job_url = str(job.get("jobUrl") or "")
        items.append(
            DiscoveredJobItem(
                company_name=board_name.replace("-", " ").title(),
                job_title=str(job.get("title") or "Software Role"),
                description=desc[:8000],
                required_skills=extract_skills_from_text(desc),
                experience_requirement=extract_experience_requirement(desc),
                location=loc or None,
                work_mode="Remote" if job.get("isRemote") else infer_work_mode(desc, loc),
                salary_text=None,
                job_url=job_url,
                source_type="ashby",
                source_external_id=str(job.get("id") or ""),
                hr_email=emails[0] if emails else None,
                contact_source=job_url if emails else None,
                official_posting_source=True,
                company_url=job_url,
            )
        )
    return items


def fetch_adzuna_jobs(
    keywords: List[str],
    location: str,
    client: httpx.Client,
    limit: int = 20,
) -> List[DiscoveredJobItem]:
    if not (settings.adzuna_app_id.strip() and settings.adzuna_app_key.strip()):
        return []
    resp = client.get(
        "https://api.adzuna.com/v1/api/jobs/in/search/1",
        params={
            "app_id": settings.adzuna_app_id,
            "app_key": settings.adzuna_app_key,
            "what": " ".join(keywords[:3]) or "software developer",
            "where": location or "Noida",
            "results_per_page": limit,
        },
    )
    if resp.status_code != 200:
        return []

    items: List[DiscoveredJobItem] = []
    for job in resp.json().get("results") or []:
        desc = _strip_html(str(job.get("description") or ""))
        emails = extract_emails_from_text(desc)
        company = str((job.get("company") or {}).get("display_name") or "Unknown Company")
        loc = str((job.get("location") or {}).get("display_name") or location)
        sal_min = job.get("salary_min")
        sal_max = job.get("salary_max")
        salary_text = f"{int(sal_min)}-{int(sal_max)}" if sal_min and sal_max else None
        job_url = str(job.get("redirect_url") or "")
        items.append(
            DiscoveredJobItem(
                company_name=company,
                job_title=str(job.get("title") or "Software Role"),
                description=desc[:8000],
                required_skills=extract_skills_from_text(desc),
                experience_requirement=extract_experience_requirement(desc),
                location=loc,
                work_mode=infer_work_mode(desc, loc),
                salary_text=salary_text,
                job_url=job_url,
                source_type="adzuna",
                source_external_id=str(job.get("id") or ""),
                hr_email=emails[0] if emails else None,
                contact_source="Adzuna listing" if emails else None,
                official_posting_source=False,
            )
        )
    return items


def fetch_jooble_jobs(
    keywords: List[str],
    location: str,
    client: httpx.Client,
    limit: int = 20,
) -> List[DiscoveredJobItem]:
    if not settings.jooble_api_key.strip():
        return []
    resp = client.post(
        f"https://jooble.org/api/{settings.jooble_api_key}",
        json={"keywords": " ".join(keywords[:3]) or "developer", "location": location or "India"},
    )
    if resp.status_code != 200:
        return []

    items: List[DiscoveredJobItem] = []
    for job in (resp.json().get("jobs") or [])[:limit]:
        desc = _strip_html(str(job.get("snippet") or ""))
        emails = extract_emails_from_text(desc)
        loc = str(job.get("location") or location)
        items.append(
            DiscoveredJobItem(
                company_name=str(job.get("company") or "Unknown Company"),
                job_title=str(job.get("title") or "Software Role"),
                description=desc[:8000],
                required_skills=extract_skills_from_text(desc),
                experience_requirement=extract_experience_requirement(desc),
                location=loc,
                work_mode=infer_work_mode(desc, loc),
                salary_text=job.get("salary") or None,
                job_url=str(job.get("link") or ""),
                source_type="jooble",
                source_external_id=str(job.get("id") or ""),
                hr_email=emails[0] if emails else None,
                contact_source="Jooble listing" if emails else None,
                official_posting_source=False,
            )
        )
    return items


def fetch_jsearch_jobs(
    keywords: List[str],
    location: str,
    client: httpx.Client,
    limit: int = 20,
) -> List[DiscoveredJobItem]:
    if not settings.jsearch_rapidapi_key.strip():
        return []
    resp = client.get(
        "https://jsearch.p.rapidapi.com/search",
        params={"query": f"{' '.join(keywords[:3]) or 'developer'} in {location or 'India'}", "num_pages": "1"},
        headers={
            "X-RapidAPI-Key": settings.jsearch_rapidapi_key,
            "X-RapidAPI-Host": "jsearch.p.rapidapi.com",
        },
    )
    if resp.status_code != 200:
        return []

    items: List[DiscoveredJobItem] = []
    for job in (resp.json().get("data") or [])[:limit]:
        desc = _strip_html(str(job.get("job_description") or ""))
        emails = extract_emails_from_text(desc)
        loc = ", ".join(filter(None, [job.get("job_city"), job.get("job_country")])) or location
        job_url = str(job.get("job_apply_link") or "")
        items.append(
            DiscoveredJobItem(
                company_name=str(job.get("employer_name") or "Unknown Company"),
                job_title=str(job.get("job_title") or "Software Role"),
                description=desc[:8000],
                required_skills=extract_skills_from_text(desc),
                experience_requirement=extract_experience_requirement(desc),
                location=loc,
                work_mode="Remote" if job.get("job_is_remote") else infer_work_mode(desc, loc),
                salary_text=None,
                job_url=job_url,
                source_type="jsearch",
                source_external_id=str(job.get("job_id") or ""),
                hr_email=emails[0] if emails else None,
                contact_source="JSearch listing" if emails else None,
                official_posting_source=False,
                company_url=job.get("employer_website"),
            )
        )
    return items
