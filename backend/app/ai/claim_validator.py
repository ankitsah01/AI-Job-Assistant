import re
from typing import Dict, List

from app.ai.base import EmailDraftResult

# Skills we monitor to detect hallucinated claims if absent from candidate profile/resume
TECH_GUARD_TERMS = [
    "Kubernetes",
    "Rust",
    "Go",
    "Golang",
    "Scala",
    "Ruby on Rails",
    "AWS Solutions Architect",
    "C++",
    "C#",
    ".NET",
    "Swift",
    "Kotlin",
    "GraphQL",
    "Terraform",
    "Kafka",
    "Spark",
    "Salesforce",
    "SAP",
]

INFLATED_YEARS_PATTERN = re.compile(r"\b([2-9]|1\d)\+?\s+years?\s+of\s+(?:professional\s+)?experience\b", re.I)


class ClaimValidationError(ValueError):
    """Raised when an AI-generated draft contains ungrounded or hallucinated claims."""


def _candidate_corpus(profile_context: Dict) -> str:
    parts: List[str] = [
        str(profile_context.get("education", "")),
        " ".join(profile_context.get("skills") or []),
        str(profile_context.get("resume_text") or ""),
    ]
    for exp in profile_context.get("experience") or []:
        parts.append(f"{exp.get('organization', '')} {exp.get('role', '')} {exp.get('duration', '')}")
    for proj in profile_context.get("projects") or []:
        parts.append(f"{proj.get('name', '')} {proj.get('description', '')}")
    return " ".join(parts).lower()


def validate_email_claims(
    draft: EmailDraftResult,
    profile_context: Dict,
    company_name: str,
    job_title: str,
) -> EmailDraftResult:
    """Reject hallucinated skills, fabricated experience years, or missing company/role."""
    combined_email = f"{draft.subject}\n{draft.body}"
    combined_lower = combined_email.lower()
    corpus = _candidate_corpus(profile_context)

    if company_name.lower() not in combined_lower:
        raise ClaimValidationError(f"Generated email must mention company '{company_name}'.")

    if job_title.lower() not in combined_lower:
        raise ClaimValidationError(f"Generated email must mention job title '{job_title}'.")

    if INFLATED_YEARS_PATTERN.search(combined_email):
        raise ClaimValidationError("Generated email claims multi-year experience inconsistent with candidate profile.")

    for skill in draft.highlighted_skills:
        if skill.strip() and skill.lower() not in corpus:
            raise ClaimValidationError(
                f"Generated email highlights unverified skill '{skill}' not found in profile or resume."
            )

    for term in TECH_GUARD_TERMS:
        pattern = r"(?<![a-z0-9])" + re.escape(term.lower()) + r"(?![a-z0-9])"
        if re.search(pattern, combined_lower) and not re.search(pattern, corpus):
            raise ClaimValidationError(
                f"Generated email mentions '{term}', which is absent from candidate profile/resume."
            )

    return draft
