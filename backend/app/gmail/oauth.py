import base64
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models.oauth_token import OAuthToken
from app.services.crypto_service import decrypt_secret, encrypt_secret

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GMAIL_PROFILE_URL = "https://gmail.googleapis.com/gmail/v1/users/me/profile"

# Minimum necessary scopes: readonly for inbox scan, send for user-approved applications (Phase 8).
GMAIL_READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"


def is_google_oauth_configured() -> bool:
    return bool(settings.google_client_id.strip() and settings.google_client_secret.strip())


def _pkce_pair() -> Tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def create_oauth_state_token(owner_email: str, code_verifier: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": owner_email,
        "cv": code_verifier,
        "nonce": secrets.token_hex(12),
        "purpose": "gmail_oauth_state",
        "exp": int((now + timedelta(minutes=10)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def verify_oauth_state_token(state: str) -> Dict[str, Any]:
    try:
        payload = jwt.decode(state, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired OAuth state parameter.",
        ) from exc

    if payload.get("purpose") != "gmail_oauth_state" or not payload.get("cv"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed OAuth state parameter.",
        )
    return payload


def build_gmail_authorization_url(owner_email: str, include_send_scope: bool = False) -> str:
    if not is_google_oauth_configured():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET must be set in .env before connecting Gmail.",
        )

    code_verifier, code_challenge = _pkce_pair()
    state = create_oauth_state_token(owner_email, code_verifier)
    scope_str = (
        f"{GMAIL_READONLY_SCOPE} {GMAIL_SEND_SCOPE}"
        if include_send_scope
        else GMAIL_READONLY_SCOPE
    )

    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": scope_str,
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "login_hint": owner_email,
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"


def exchange_code_for_tokens(
    db: Session,
    code: str,
    state: str,
    http_client: Optional[httpx.Client] = None,
) -> OAuthToken:
    state_payload = verify_oauth_state_token(state)
    code_verifier = str(state_payload["cv"])

    if not is_google_oauth_configured():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google OAuth credentials are not configured.",
        )

    own_client = http_client is None
    client = http_client or httpx.Client(timeout=15.0)
    try:
        token_resp = client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": settings.google_redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": code_verifier,
            },
        )
        if token_resp.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Google token exchange failed ({token_resp.status_code}).",
            )
        token_data = token_resp.json()
        access_token = token_data.get("access_token")
        if not access_token:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Google did not return an access_token.",
            )

        profile_resp = client.get(
            GMAIL_PROFILE_URL,
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if profile_resp.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Failed to read connected Gmail profile.",
            )
        account_email = profile_resp.json().get("emailAddress", settings.owner_email)
    finally:
        if own_client:
            client.close()

    expires_in = int(token_data.get("expires_in", 3600))
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
    scopes = [s for s in str(token_data.get("scope", GMAIL_READONLY_SCOPE)).split(" ") if s]
    refresh_token = token_data.get("refresh_token")

    existing = db.scalar(select(OAuthToken).where(OAuthToken.provider == "gmail"))
    encrypted_access = encrypt_secret(access_token)
    encrypted_refresh = encrypt_secret(refresh_token) if refresh_token else None

    if existing is None:
        record = OAuthToken(
            provider="gmail",
            account_email=account_email,
            encrypted_access_token=encrypted_access,
            encrypted_refresh_token=encrypted_refresh,
            scopes=scopes,
            expires_at=expires_at,
        )
        db.add(record)
    else:
        existing.account_email = account_email
        existing.encrypted_access_token = encrypted_access
        if encrypted_refresh is not None:
            existing.encrypted_refresh_token = encrypted_refresh
        existing.scopes = scopes
        existing.expires_at = expires_at
        record = existing

    db.commit()
    db.refresh(record)
    return record


def get_valid_gmail_access_token(
    db: Session,
    http_client: Optional[httpx.Client] = None,
) -> Tuple[str, OAuthToken]:
    """Return a decrypted Gmail access token, refreshing automatically if expired."""
    token_record = db.scalar(select(OAuthToken).where(OAuthToken.provider == "gmail"))
    if token_record is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Gmail account is not connected.",
        )

    now = datetime.now(timezone.utc)
    expires_at = token_record.expires_at
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    if expires_at is None or expires_at > now + timedelta(seconds=60):
        return decrypt_secret(token_record.encrypted_access_token), token_record

    if not token_record.encrypted_refresh_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Gmail access token expired and no refresh token is stored. Reconnect Gmail.",
        )

    refresh_token = decrypt_secret(token_record.encrypted_refresh_token)
    own_client = http_client is None
    client = http_client or httpx.Client(timeout=15.0)
    try:
        resp = client.post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
        if resp.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Failed to refresh Gmail OAuth token. Please reconnect Gmail.",
            )
        refreshed = resp.json()
    finally:
        if own_client:
            client.close()

    new_access_token = refreshed.get("access_token")
    if not new_access_token:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Google refresh response missing access_token.",
        )

    token_record.encrypted_access_token = encrypt_secret(new_access_token)
    token_record.expires_at = now + timedelta(seconds=int(refreshed.get("expires_in", 3600)))
    db.commit()
    db.refresh(token_record)
    return new_access_token, token_record
