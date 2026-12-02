from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database.session import get_db
from app.schemas.common import AuthUserResponse, LoginRequest
from app.services.audit_service import log_audit_event
from app.services.auth_service import create_access_token, get_current_owner, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=AuthUserResponse)
def login(payload: LoginRequest, response: Response, db: Session = Depends(get_db)):
    """Authenticate single owner user and set an httpOnly JWT session cookie."""
    if not settings.owner_password_hash:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="OWNER_PASSWORD_HASH is not configured on the server.",
        )

    is_valid_email = payload.email.lower() == settings.owner_email.lower()
    is_valid_pw = verify_password(payload.password, settings.owner_password_hash)

    if not (is_valid_email and is_valid_pw):
        log_audit_event(
            db,
            actor=payload.email,
            action="login_failed",
            entity_type="auth",
            details={"reason": "invalid_credentials"},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    token = create_access_token(settings.owner_email)
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.jwt_expire_minutes * 60,
        path="/",
    )
    log_audit_event(
        db,
        actor=settings.owner_email,
        action="login_succeeded",
        entity_type="auth",
    )
    return AuthUserResponse(email=settings.owner_email, authenticated=True)


@router.post("/logout")
def logout(response: Response, current_owner: str = Depends(get_current_owner), db: Session = Depends(get_db)):
    """Clear the httpOnly authentication cookie."""
    response.delete_cookie(key=settings.auth_cookie_name, path="/")
    log_audit_event(db, actor=current_owner, action="logout", entity_type="auth")
    return {"authenticated": False}


@router.get("/me", response_model=AuthUserResponse)
def me(current_owner: str = Depends(get_current_owner)):
    """Return currently authenticated owner identity."""
    return AuthUserResponse(email=current_owner, authenticated=True)
