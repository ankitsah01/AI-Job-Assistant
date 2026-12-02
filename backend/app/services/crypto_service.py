import hashlib
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings


def get_fernet() -> Fernet:
    """Return a Fernet cipher initialized from TOKEN_ENCRYPTION_KEY."""
    key = settings.token_encryption_key.strip()
    if not key:
        raise RuntimeError(
            "TOKEN_ENCRYPTION_KEY is not configured. Generate one with Fernet.generate_key()."
        )
    return Fernet(key.encode("utf-8"))


def encrypt_secret(plaintext: str) -> str:
    """Encrypt sensitive token strings before saving to the database."""
    return get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    """Decrypt stored OAuth tokens."""
    try:
        return get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Failed to decrypt token with current TOKEN_ENCRYPTION_KEY.") from exc


def compute_approval_hash(
    recipient_email: str,
    email_subject: str,
    email_body: str,
    resume_id: Optional[int],
) -> str:
    """Compute tamper-evident SHA-256 hash of exact approved email content and attachment."""
    payload = f"{recipient_email.strip().lower()}\n---\n{email_subject}\n---\n{email_body}\n---\n{resume_id or ''}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
