from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.resume import ResumeVersion
from app.resume.service import create_resume_version, get_resume_bytes, get_resume_file_path, set_default_resume
from app.services.audit_service import log_audit_event
from app.services.auth_service import get_current_owner

router = APIRouter(prefix="/api/resumes", tags=["resumes"])


@router.get("")
def list_resumes(
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    resumes = db.scalars(
        select(ResumeVersion).order_by(ResumeVersion.is_default.desc(), ResumeVersion.created_at.desc())
    ).all()
    return {"items": resumes, "total": len(resumes)}


@router.post("/upload")
async def upload_resume(
    file: UploadFile = File(...),
    version_name: str = Form(default="Primary Resume"),
    category: str = Form(default="general"),
    is_default: bool = Form(default=False),
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    content = await file.read()
    return create_resume_version(
        db=db,
        actor=current_owner,
        original_filename=file.filename or "resume.pdf",
        content=content,
        version_name=version_name,
        category=category,
        is_default=is_default,
    )


@router.post("/{resume_id}/set-default")
def make_default_resume(
    resume_id: int,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    return set_default_resume(db=db, resume_id=resume_id, actor=current_owner)


@router.get("/{resume_id}/download")
def download_resume(
    resume_id: int,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    resume = db.get(ResumeVersion, resume_id)
    if resume is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found.")
    pdf_bytes = get_resume_bytes(resume, db=db)
    safe_name = resume.original_filename.replace('"', "")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@router.delete("/{resume_id}")
def delete_resume(
    resume_id: int,
    current_owner: str = Depends(get_current_owner),
    db: Session = Depends(get_db),
):
    resume = db.get(ResumeVersion, resume_id)
    if resume is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found.")
    try:
        file_path = get_resume_file_path(resume)
        file_path.unlink(missing_ok=True)
    except HTTPException:
        pass
    db.delete(resume)
    db.commit()
    log_audit_event(db, actor=current_owner, action="resume_deleted", entity_type="resume", entity_id=str(resume_id))
    return {"deleted": True}
