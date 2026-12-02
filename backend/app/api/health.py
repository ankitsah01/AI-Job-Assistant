from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.database.session import get_db

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
def health_check(db: Session = Depends(get_db)):
    """Public health endpoint checking database connectivity and safety flags."""
    db.execute(text("SELECT 1"))
    return {
        "status": "ok",
        "app_name": settings.app_name,
        "environment": settings.app_env,
        "database": "connected",
        "gmail_send_enabled": settings.gmail_send_enabled,
    }
