from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Job


def writable_job(db: Session, job_id: int) -> Job:
    """Serialize job changes with archiving and removal in PostgreSQL."""
    job = db.scalar(select(Job).where(Job.id == job_id).with_for_update())
    if job is None:
        raise HTTPException(404, "Job not found")
    if job.status == "archived":
        raise HTTPException(409, "Restore the archived job before making changes.")
    return job
