from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import Application, Candidate, Job
from app.models.entities import ResumePDF, ResumeUploadRequest
from app.services.duplicates import reserve_resume
from app.services.resume_parser import MAX_RESUME_BYTES, ResumeProcessingError, extract_resume_text

router = APIRouter(tags=["resumes"])


class ResumeRead(BaseModel):
    filename: str | None
    text: str | None
    has_pdf: bool


def active_candidate(application_id: int, db: Session = Depends(get_db)) -> Candidate:
    application = db.get(Application, application_id)
    if not application or application.status != "active":
        raise HTTPException(404, "Application not found")
    return application.candidate


@router.get("/applications/{application_id}/resume")
def read_resume(response: Response, candidate: Candidate = Depends(active_candidate),
                db: Session = Depends(get_db)) -> ResumeRead:
    response.headers["Cache-Control"] = "private, no-store"
    pdf_id = db.scalar(select(ResumePDF.candidate_id).where(ResumePDF.candidate_id == candidate.id))
    return ResumeRead(filename=candidate.resume_filename, text=candidate.resume_text, has_pdf=pdf_id is not None)


@router.get("/applications/{application_id}/resume/pdf", response_class=Response,
            responses={200: {"content": {"application/pdf": {}}}})
def open_pdf(candidate: Candidate = Depends(active_candidate), db: Session = Depends(get_db)) -> Response:
    pdf = db.get(ResumePDF, candidate.id)
    if pdf is None:
        raise HTTPException(404, "Original PDF unavailable")
    return Response(pdf.contents, media_type="application/pdf", headers={
        "Content-Disposition": 'inline; filename="resume.pdf"',
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })


class ResumeUploadRead(BaseModel):
    application_id: int
    job_id: int
    candidate_id: int
    candidate_name: str
    resume_filename: str
    extracted_characters: int


def upload_response(application: Application) -> ResumeUploadRead:
    candidate = application.candidate
    return ResumeUploadRead(
        application_id=application.id,
        job_id=application.job_id,
        candidate_id=candidate.id,
        candidate_name=candidate.full_name,
        resume_filename=candidate.resume_filename,
        extracted_characters=len(candidate.resume_text),
    )


@router.post(
    "/jobs/{job_id}/applications/upload",
    response_model=ResumeUploadRead,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a PDF or DOCX resume for a job",
)
async def upload_resume_for_job(
    job_id: int,
    full_name: Annotated[str, Form(min_length=1, max_length=200)],
    resume: Annotated[UploadFile, File()],
    email: Annotated[str | None, Form(max_length=320)] = None,
    upload_id: Annotated[UUID | None, Form()] = None,
    db: Session = Depends(get_db),
) -> ResumeUploadRead:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    filename = resume.filename or ""
    contents = await resume.read(MAX_RESUME_BYTES + 1)
    if len(contents) > MAX_RESUME_BYTES:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Resume must be 10 MB or smaller")

    try:
        safe_filename, resume_text = extract_resume_text(filename, contents)
    except ResumeProcessingError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    candidate_name = full_name.strip()
    if not candidate_name:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Candidate name cannot be blank")

    normalized_email = email.strip() if email and email.strip() else None

    def retry_response(previous: ResumeUploadRequest) -> ResumeUploadRead:
        existing = db.get(Application, previous.application_id)
        saved = existing.candidate
        if (existing.job_id != job_id or saved.resume_text != resume_text
                or saved.full_name != candidate_name or saved.email != normalized_email
                or saved.resume_filename != safe_filename):
            raise HTTPException(409, "This upload was already saved with different details.")
        return upload_response(existing)

    if upload_id and (previous := db.get(ResumeUploadRequest, str(upload_id))):
        return retry_response(previous)

    candidate = Candidate(
        full_name=candidate_name,
        email=normalized_email,
        resume_filename=safe_filename,
        resume_text=resume_text,
    )
    db.add(candidate)
    db.flush()
    if filename.strip().lower().endswith(".pdf"):
        db.add(ResumePDF(candidate_id=candidate.id, contents=contents))

    application = Application(job_id=job_id, candidate_id=candidate.id)
    db.add(application)
    db.flush()
    if upload_id:
        db.add(ResumeUploadRequest(id=str(upload_id), application_id=application.id))
    try:
        reserve_resume(db, application, resume_text)
        db.commit()
    except (IntegrityError, HTTPException) as error:
        db.rollback()
        previous = db.get(ResumeUploadRequest, str(upload_id)) if upload_id else None
        if previous:
            return retry_response(previous)
        if isinstance(error, IntegrityError):
            raise HTTPException(409, "This resume has already been added to the job.") from error
        raise
    return upload_response(application)
