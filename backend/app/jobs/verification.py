import re
from typing import List, Optional, Tuple
from urllib.parse import urlparse

import dns.exception
import dns.resolver

from app.models.enums import ContactVerificationStatus

EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
NOREPLY_LOCAL_PREFIXES = (
    "noreply",
    "no-reply",
    "donotreply",
    "do-not-reply",
    "bounce",
    "mailer-daemon",
)
DISPOSABLE_OR_INVALID_EXT = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js")

KNOWN_SKILLS = [
    "Java",
    "Spring Boot",
    "JavaScript",
    "TypeScript",
    "React",
    "React.js",
    "Node.js",
    "Python",
    "FastAPI",
    "Django",
    "Flask",
    "MySQL",
    "PostgreSQL",
    "SQL",
    "REST APIs",
    "REST API",
    "Docker",
    "Kubernetes",
    "Git",
    "HTML",
    "CSS",
    "Tailwind CSS",
    "WordPress",
    "AI",
    "LLM",
    "LangChain",
    "Gemini",
]


def normalize_company_name(name: str) -> str:
    cleaned = re.sub(
        r"\b(pvt\.?\s*ltd\.?|private\s+limited|inc\.?|llc|llp|corp\.?|limited)\b",
        "",
        name.lower(),
    )
    return re.sub(r"\s+", " ", cleaned).strip(" ,.-") or name.lower().strip()


def normalize_job_title(title: str) -> str:
    return re.sub(r"\s+", " ", title.lower()).strip()


def extract_emails_from_text(text: str) -> List[str]:
    found: List[str] = []
    seen = set()
    for match in EMAIL_PATTERN.findall(text or ""):
        addr = match.strip().lower()
        if addr.endswith(DISPOSABLE_OR_INVALID_EXT):
            continue
        local = addr.split("@", 1)[0]
        if any(local.startswith(prefix) for prefix in NOREPLY_LOCAL_PREFIXES):
            continue
        if addr not in seen:
            seen.add(addr)
            found.append(addr)
    return found


def extract_skills_from_text(text: str) -> List[str]:
    lowered = (text or "").lower()
    matched: List[str] = []
    for skill in KNOWN_SKILLS:
        pattern = r"(?<![a-z0-9])" + re.escape(skill.lower()) + r"(?![a-z0-9])"
        if re.search(pattern, lowered):
            matched.append(skill)
    return matched


def extract_experience_requirement(text: str) -> Optional[str]:
    match = re.search(
        r"(\b0\s*[-–to]+\s*[123]\s*years?\b|\b[1-9]\+?\s*years?\b|\bfresher\b|\bentry[- ]level\b)",
        text or "",
        flags=re.IGNORECASE,
    )
    return match.group(1).strip() if match else None


def infer_work_mode(text: str, location: str = "") -> str:
    combined = f"{text} {location}".lower()
    if "remote" in combined:
        return "Remote"
    if "hybrid" in combined:
        return "Hybrid"
    return "On-site"


def extract_domain_from_url(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    host = urlparse(url).netloc.lower().split(":", 1)[0]
    if host.startswith("www."):
        host = host[4:]
    return host or None


def check_domain_mx(domain: str, resolver: Optional[dns.resolver.Resolver] = None) -> bool:
    """Return True if domain has at least one MX record."""
    if not domain or "." not in domain:
        return False
    try:
        res = resolver or dns.resolver.Resolver()
        res.lifetime = 4.0
        answers = res.resolve(domain, "MX")
        return len(answers) > 0
    except (dns.exception.DNSException, OSError):
        return False


def verify_hr_contact(
    hr_email: Optional[str],
    official_posting_source: bool,
    company_url: Optional[str] = None,
    perform_mx_check: bool = True,
    mx_checker=check_domain_mx,
) -> Tuple[Optional[str], ContactVerificationStatus, Optional[bool]]:
    """Determine contact verification status (`Verified`, `Public-unverified`, `Unknown`)."""
    if not hr_email or "@" not in hr_email:
        return None, ContactVerificationStatus.UNKNOWN, None

    cleaned = hr_email.strip().lower()
    if not EMAIL_PATTERN.fullmatch(cleaned):
        return None, ContactVerificationStatus.UNKNOWN, False

    domain = cleaned.split("@", 1)[1]
    mx_valid: Optional[bool] = mx_checker(domain) if perform_mx_check else None
    if perform_mx_check and not mx_valid:
        return cleaned, ContactVerificationStatus.UNKNOWN, False

    company_domain = extract_domain_from_url(company_url)
    domain_matches_company = bool(
        company_domain and (domain == company_domain or company_domain.endswith(f".{domain}"))
    )

    if official_posting_source or domain_matches_company:
        return cleaned, ContactVerificationStatus.VERIFIED, mx_valid

    return cleaned, ContactVerificationStatus.PUBLIC_UNVERIFIED, mx_valid
