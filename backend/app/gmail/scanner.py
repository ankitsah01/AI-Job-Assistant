from collections import Counter
from typing import Any, Dict, List, Optional

import httpx
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.gmail.classifier import parse_gmail_api_message
from app.gmail.oauth import get_valid_gmail_access_token
from app.models.application import Application
from app.models.enums import ApplicationStatus
from app.models.gmail_message import GmailMessage
from app.services.audit_service import log_audit_event

GMAIL_MESSAGES_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
DEFAULT_JOB_QUERY = (
    'newer_than:30d (recruiter OR interview OR hiring OR developer OR engineer OR "job" OR opportunity)'
)


def sync_gmail_messages(
    db: Session,
    actor: str,
    max_results: int = 25,
    query: str = DEFAULT_JOB_QUERY,
    http_client: Optional[httpx.Client] = None,
) -> Dict[str, Any]:
    """Fetch, deduplicate, and classify job-related Gmail messages using read-only API."""
    own_client = http_client is None
    client = http_client or httpx.Client(timeout=20.0)
    try:
        access_token, token_record = get_valid_gmail_access_token(db, http_client=client)
        headers = {"Authorization": f"Bearer {access_token}"}

        list_resp = client.get(
            GMAIL_MESSAGES_URL,
            params={"q": query, "maxResults": max_results},
            headers=headers,
        )
        if list_resp.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Failed to list Gmail messages ({list_resp.status_code}).",
            )

        message_refs: List[Dict[str, Any]] = list_resp.json().get("messages") or []
        candidate_ids = [str(ref["id"]) for ref in message_refs if ref.get("id")]

        existing_ids = set(
            db.scalars(
                select(GmailMessage.gmail_message_id).where(
                    GmailMessage.gmail_message_id.in_(candidate_ids)
                )
            ).all()
        ) if candidate_ids else set()

        new_count = 0
        skipped_duplicates = 0
        classification_counts: Counter = Counter()

        for msg_id in candidate_ids:
            if msg_id in existing_ids:
                skipped_duplicates += 1
                continue

            detail_resp = client.get(
                f"{GMAIL_MESSAGES_URL}/{msg_id}",
                params={"format": "full"},
                headers=headers,
            )
            if detail_resp.status_code != 200:
                continue

            raw_msg = detail_resp.json()
            thread_id = raw_msg.get("threadId")

            matched_app = (
                db.scalar(
                    select(Application).where(Application.gmail_thread_id == thread_id).limit(1)
                )
                if thread_id
                else None
            )

            parsed = parse_gmail_api_message(
                raw_msg,
                is_reply_to_sent_app=matched_app is not None,
            )

            record = GmailMessage(
                gmail_message_id=parsed.gmail_message_id,
                gmail_thread_id=parsed.gmail_thread_id,
                sender=parsed.sender,
                subject=parsed.subject,
                snippet=parsed.snippet,
                body_preview=parsed.body_preview,
                classification=parsed.classification,
                extracted_company=parsed.extracted_company,
                extracted_role=parsed.extracted_role,
                extracted_hr_email=parsed.extracted_hr_email,
                received_at=parsed.received_at,
            )
            db.add(record)
            existing_ids.add(msg_id)
            new_count += 1
            classification_counts[parsed.classification] += 1

            # Update application tracking status if thread matches a sent application
            if matched_app is not None and matched_app.status == ApplicationStatus.SENT.value:
                if parsed.classification == "interview_invite":
                    matched_app.status = ApplicationStatus.INTERVIEW_SCHEDULED.value
                elif parsed.classification == "rejection":
                    matched_app.status = ApplicationStatus.REJECTED.value
                elif parsed.classification == "reply":
                    matched_app.status = ApplicationStatus.REPLIED.value

        db.commit()
    finally:
        if own_client:
            client.close()

    summary = {
        "account_email": token_record.account_email,
        "new_messages": new_count,
        "skipped_duplicates": skipped_duplicates,
        "classifications": dict(classification_counts),
    }

    log_audit_event(
        db,
        actor=actor,
        action="gmail_sync_completed",
        entity_type="gmail",
        details=summary,
    )
    return summary
