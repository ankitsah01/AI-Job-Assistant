import base64
import email.utils
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from html import unescape
from typing import Any, Dict, List, Optional, Tuple

EMAIL_REGEX = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
HTML_TAG_REGEX = re.compile(r"<[^>]+>")
WHITESPACE_REGEX = re.compile(r"\s+")

FREE_WEBMAIL_DOMAINS = {
    "gmail.com",
    "yahoo.com",
    "yahoo.co.in",
    "outlook.com",
    "hotmail.com",
    "icloud.com",
    "proton.me",
    "protonmail.com",
}

NOREPLY_PREFIXES = ("noreply", "no-reply", "donotreply", "do-not-reply", "notifications", "alerts")

INTERVIEW_KEYWORDS = (
    "interview",
    "schedule a call",
    "technical round",
    "coding challenge",
    "online assessment",
    "hackerrank",
    "codility",
    "shortlisted",
    "availability for",
    "calendly",
)

REJECTION_KEYWORDS = (
    "unfortunately",
    "regret to inform",
    "not moving forward",
    "decided not to proceed",
    "other candidates",
    "position has been filled",
    "not selected",
)

JOB_ALERT_DOMAINS = (
    "naukri.com",
    "indeed.com",
    "linkedin.com",
    "internshala.com",
    "glassdoor.com",
    "wellfound.com",
    "foundit.in",
)

RECRUITER_KEYWORDS = (
    "hiring",
    "opening",
    "opportunity",
    "job description",
    "recruiter",
    "talent acquisition",
    "hr team",
    "apply now",
    "application invitation",
    "share your resume",
    "full stack",
    "java developer",
    "spring boot",
    "backend developer",
    "software engineer",
    "python developer",
)

ROLE_PATTERNS = [
    re.compile(
        r"\b(Java(?:\s+Full[- ]Stack)?\s+Developer|Spring\s+Boot\s+Developer|"
        r"Backend\s+Developer|Full[- ]Stack\s+(?:Developer|Engineer)|"
        r"Software\s+Engineer|React\s+Developer|Python\s+Developer|"
        r"AI\s+(?:Automation|Agent)\s+(?:Engineer|Developer))\b",
        re.IGNORECASE,
    )
]


@dataclass
class ParsedGmailMessage:
    gmail_message_id: str
    gmail_thread_id: Optional[str]
    sender: str
    subject: str
    snippet: str
    body_preview: str
    classification: str
    extracted_company: Optional[str]
    extracted_role: Optional[str]
    extracted_hr_email: Optional[str]
    received_at: Optional[datetime]


def _decode_base64url(data: str) -> str:
    padded = data + "=" * (-len(data) % 4)
    raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    return raw.decode("utf-8", errors="replace")


def _extract_body_text(payload: Dict[str, Any]) -> str:
    """Recursively extract readable text/plain (fallback text/html) from Gmail MIME payload."""
    mime_type = str(payload.get("mimeType", "")).lower()
    body_data = payload.get("body", {}).get("data")

    if mime_type == "text/plain" and body_data:
        return _decode_base64url(body_data)

    parts: List[Dict[str, Any]] = payload.get("parts") or []
    plain_chunks: List[str] = []
    html_chunks: List[str] = []

    for part in parts:
        part_mime = str(part.get("mimeType", "")).lower()
        if part_mime == "text/plain" and part.get("body", {}).get("data"):
            plain_chunks.append(_decode_base64url(part["body"]["data"]))
        elif part_mime == "text/html" and part.get("body", {}).get("data"):
            html_chunks.append(_decode_base64url(part["body"]["data"]))
        elif part.get("parts"):
            nested = _extract_body_text(part)
            if nested:
                plain_chunks.append(nested)

    if plain_chunks:
        return "\n".join(plain_chunks)
    if html_chunks:
        text = unescape(HTML_TAG_REGEX.sub(" ", "\n".join(html_chunks)))
        return WHITESPACE_REGEX.sub(" ", text).strip()
    if body_data:
        text = unescape(HTML_TAG_REGEX.sub(" ", _decode_base64url(body_data)))
        return WHITESPACE_REGEX.sub(" ", text).strip()
    return ""


def _header_map(payload: Dict[str, Any]) -> Dict[str, str]:
    headers: Dict[str, str] = {}
    for item in payload.get("headers") or []:
        name = str(item.get("name", "")).strip().lower()
        value = str(item.get("value", "")).strip()
        if name and name not in headers:
            headers[name] = value
    return headers


def _parse_sender(from_header: str, reply_to_header: str, body: str) -> Tuple[str, Optional[str]]:
    display_name, from_addr = email.utils.parseaddr(from_header)
    _, reply_addr = email.utils.parseaddr(reply_to_header)

    candidates = [addr.strip().lower() for addr in (reply_addr, from_addr) if addr and "@" in addr]
    for addr in candidates:
        local = addr.split("@", 1)[0]
        if not any(local.startswith(prefix) for prefix in NOREPLY_PREFIXES):
            return display_name.strip(), addr

    # Search body for a non-noreply email address
    for match in EMAIL_REGEX.findall(body):
        candidate = match.lower()
        local = candidate.split("@", 1)[0]
        if not any(local.startswith(prefix) for prefix in NOREPLY_PREFIXES):
            return display_name.strip(), candidate

    return display_name.strip(), (candidates[0] if candidates else None)


def _infer_company(display_name: str, hr_email: Optional[str], subject: str) -> Optional[str]:
    subject_match = re.search(
        r"\b(?:at|with|from)\s+([A-Z][A-Za-z0-9&.\- ]{1,45}?)(?:\s*[-|,:]|\s+for\b|$)",
        subject,
    )
    if subject_match:
        return subject_match.group(1).strip()

    if hr_email and "@" in hr_email:
        domain = hr_email.split("@", 1)[1].lower()
        if domain not in FREE_WEBMAIL_DOMAINS and not any(d in domain for d in JOB_ALERT_DOMAINS):
            company_part = domain.split(".")[0]
            if company_part and len(company_part) > 1:
                return company_part.replace("-", " ").title()

    if display_name and not any(word in display_name.lower() for word in ("noreply", "no-reply", "alerts")):
        cleaned = re.sub(r"\b(hr|recruiting|careers|talent|team)\b", "", display_name, flags=re.I).strip(" -|,")
        if cleaned:
            return cleaned[:100]

    return None


def _infer_role(subject: str, body: str) -> Optional[str]:
    combined = f"{subject}\n{body[:1500]}"
    for pattern in ROLE_PATTERNS:
        match = pattern.search(combined)
        if match:
            return match.group(1).strip()
    return None


def classify_message_text(
    sender: str,
    subject: str,
    body: str,
    hr_email: Optional[str],
    is_reply_to_sent_app: bool = False,
) -> str:
    combined = f"{subject}\n{body[:3000]}".lower()
    sender_lower = sender.lower()

    if any(kw in combined for kw in INTERVIEW_KEYWORDS):
        return "interview_invite"

    if any(kw in combined for kw in REJECTION_KEYWORDS):
        return "rejection"

    if is_reply_to_sent_app:
        return "reply"

    if any(dom in sender_lower for dom in JOB_ALERT_DOMAINS) or "job alert" in combined:
        return "job_alert"

    if any(kw in combined for kw in RECRUITER_KEYWORDS):
        if hr_email and any(
            hr_email.split("@", 1)[0].startswith(p) for p in NOREPLY_PREFIXES
        ):
            return "job_alert"
        return "recruiter_invite"

    return "other"


def parse_gmail_api_message(
    raw_message: Dict[str, Any],
    is_reply_to_sent_app: bool = False,
) -> ParsedGmailMessage:
    """Convert raw Gmail API message JSON into a structured, classified record."""
    payload = raw_message.get("payload") or {}
    headers = _header_map(payload)
    from_header = headers.get("from", "Unknown")
    reply_to_header = headers.get("reply-to", "")
    subject = headers.get("subject", "(No Subject)")
    snippet = str(raw_message.get("snippet", "")).strip()
    body_text = _extract_body_text(payload) or snippet

    display_name, hr_email = _parse_sender(from_header, reply_to_header, body_text)
    classification = classify_message_text(
        sender=from_header,
        subject=subject,
        body=body_text,
        hr_email=hr_email,
        is_reply_to_sent_app=is_reply_to_sent_app,
    )
    extracted_company = _infer_company(display_name, hr_email, subject)
    extracted_role = _infer_role(subject, body_text)

    received_at: Optional[datetime] = None
    internal_date = raw_message.get("internalDate")
    if internal_date:
        try:
            received_at = datetime.fromtimestamp(int(internal_date) / 1000.0, tz=timezone.utc)
        except (ValueError, TypeError):
            received_at = None

    return ParsedGmailMessage(
        gmail_message_id=str(raw_message["id"]),
        gmail_thread_id=raw_message.get("threadId"),
        sender=from_header[:300],
        subject=subject[:500],
        snippet=snippet[:1000],
        body_preview=body_text[:2000],
        classification=classification,
        extracted_company=extracted_company,
        extracted_role=extracted_role,
        extracted_hr_email=hr_email,
        received_at=received_at,
    )
