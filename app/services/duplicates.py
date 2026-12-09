import hashlib

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Application, Candidate
from app.models.entities import ResumeFingerprint


def fingerprint(text: str) -> str:
    normalized = " ".join(text.casefold().split())
    return hashlib.sha256(normalized.encode()).hexdigest()


def duplicate_error(application_id: int) -> HTTPException:
    return HTTPException(409, f"This resume is already attached to this job (application #{application_id}).")


def reserve_resume(db: Session, application: Application, text: str | None):
    if not text:
        return
    key = fingerprint(text)
    existing = db.get(ResumeFingerprint, (application.job_id, key))
    if existing:
        raise duplicate_error(existing.application_id)
    # Older applications predate the fingerprint index. Leave historical records intact.
    legacy = select(Application.id, Candidate.resume_text).join(Application.candidate).outerjoin(
        ResumeFingerprint, ResumeFingerprint.application_id == Application.id
    ).where(Application.job_id == application.job_id, Application.id != application.id,
            ResumeFingerprint.application_id.is_(None), Candidate.resume_text.is_not(None))
    for app_id, resume in db.execute(legacy):
        if fingerprint(resume) == key:
            raise duplicate_error(app_id)
    db.add(ResumeFingerprint(job_id=application.job_id, digest=key, application_id=application.id))
