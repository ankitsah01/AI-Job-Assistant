from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.ai.service import analyze_job_with_ai, generate_application_draft
from app.database.session import get_db
from app.services.auth_service import get_current_owner

router = APIRouter(prefix="/api/ai", tags=["ai"])


class DraftEmailRequest(BaseModel):
    resume_id: Optional[int] = None


@router.post("/jobs/{job_id}/analyze")
async def analyze_job_endpoint(
    job_id: int,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    return await analyze_job_with_ai(db=db, job_id=job_id, actor=current_owner)


@router.post("/jobs/{job_id}/draft-email")
async def draft_email_endpoint(
    job_id: int,
    payload: Optional[DraftEmailRequest] = None,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    req = payload or DraftEmailRequest()
    return await generate_application_draft(
        db=db,
        job_id=job_id,
        actor=current_owner,
        resume_id=req.resume_id,
    )
