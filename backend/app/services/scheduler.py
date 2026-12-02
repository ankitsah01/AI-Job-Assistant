import logging
from typing import Optional

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import select

from app.config import settings
from app.database.session import SessionLocal
from app.gmail.scanner import sync_gmail_messages
from app.models.oauth_token import OAuthToken

logger = logging.getLogger(__name__)

_scheduler: Optional[BackgroundScheduler] = None


def scheduled_gmail_scan() -> None:
    """Background job: read-only Gmail scan when OAuth is connected."""
    db = SessionLocal()
    try:
        token = db.scalar(select(OAuthToken).where(OAuthToken.provider == "gmail"))
        if token is None:
            return
        summary = sync_gmail_messages(db=db, actor="scheduler")
        logger.info("Scheduled Gmail sync completed: %s", summary)
    except Exception:
        logger.exception("Scheduled Gmail sync failed.")
    finally:
        db.close()


def start_scheduler() -> None:
    global _scheduler
    if not settings.enable_background_scheduler or _scheduler is not None:
        return
    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.add_job(
        scheduled_gmail_scan,
        trigger="interval",
        minutes=settings.gmail_poll_interval_minutes,
        id="gmail_inbox_scan",
        replace_existing=True,
    )
    scheduler.start()
    _scheduler = scheduler
    logger.info(
        "Background scheduler started (Gmail scan every %d min).",
        settings.gmail_poll_interval_minutes,
    )


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
        logger.info("Background scheduler stopped.")
