from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database.session import get_db
from app.gmail.oauth import (
    build_gmail_authorization_url,
    exchange_code_for_tokens,
    is_google_oauth_configured,
)
from app.gmail.scanner import DEFAULT_JOB_QUERY, sync_gmail_messages
from app.models.gmail_message import GmailMessage
from app.models.oauth_token import OAuthToken
from app.services.audit_service import log_audit_event
from app.services.auth_service import get_current_owner

router = APIRouter(prefix="/api/gmail", tags=["gmail"])


class GmailSyncRequest(BaseModel):
    max_results: int = Field(default=25, ge=1, le=100)
    query: str = Field(default=DEFAULT_JOB_QUERY, min_length=1, max_length=500)


@router.get("/status")
def gmail_status(
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    """Return Gmail OAuth connection status, granted scopes, and message count."""
    token = db.scalar(select(OAuthToken).where(OAuthToken.provider == "gmail"))
    total_messages = db.scalar(select(func.count(GmailMessage.id))) or 0
    return {
        "connected": token is not None,
        "oauth_configured": is_google_oauth_configured(),
        "account_email": token.account_email if token else None,
        "scopes": token.scopes if token else [],
        "total_messages": total_messages,
        "gmail_send_enabled": settings.gmail_send_enabled,
    }


@router.get("/connect")
def connect_gmail(
    include_send: bool = Query(default=True),
    current_owner: str = Depends(get_current_owner),
):
    """Generate a Google OAuth 2.0 authorization URL with PKCE and signed state."""
    auth_url = build_gmail_authorization_url(current_owner, include_send_scope=include_send)
    return {"authorization_url": auth_url}


@router.get("/callback")
def gmail_oauth_callback(
    code: str,
    state: str,
    db: Session = Depends(get_db),
):
    """Handle Google OAuth redirect, encrypt tokens at rest, and redirect to frontend."""
    token_record = exchange_code_for_tokens(db, code=code, state=state)
    log_audit_event(
        db,
        actor=token_record.account_email,
        action="gmail_connected",
        entity_type="oauth_token",
        entity_id=str(token_record.id),
        details={"scopes": token_record.scopes},
    )
    return RedirectResponse(url=f"{settings.frontend_url}/gmail?connected=1")


@router.post("/disconnect")
def disconnect_gmail(
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    """Remove stored Gmail OAuth tokens from the database."""
    token = db.scalar(select(OAuthToken).where(OAuthToken.provider == "gmail"))
    if token is not None:
        db.delete(token)
        db.commit()
    log_audit_event(db, actor=current_owner, action="gmail_disconnected", entity_type="oauth_token")
    return {"connected": False}


@router.post("/sync")
def sync_gmail(
    payload: Optional[GmailSyncRequest] = None,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    """Scan Gmail for recruiter and job-related messages (read-only)."""
    req = payload or GmailSyncRequest()
    return sync_gmail_messages(
        db=db,
        actor=current_owner,
        max_results=req.max_results,
        query=req.query,
    )


@router.get("/messages")
def list_gmail_messages(
    classification: Optional[str] = Query(default=None),
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    """List scanned and classified Gmail messages."""
    stmt = select(GmailMessage).order_by(
        GmailMessage.received_at.desc(),
        GmailMessage.processed_at.desc(),
    )
    if classification and classification != "all":
        stmt = stmt.where(GmailMessage.classification == classification)
    items = db.scalars(stmt).all()
    return {"items": items, "total": len(items)}
