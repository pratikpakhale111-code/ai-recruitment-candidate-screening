from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.schemas import ApplicationCreate, ApplicationRead
from app.api.auth import Recruiter, require_recruiter
from app.db.session import get_db
from app.models import Application, Candidate, RecruiterDecision
from app.services.job_state import writable_job
from app.services.duplicates import reserve_resume

router = APIRouter(prefix="/applications", tags=["applications"])


class DecisionCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    decision: Literal["advance", "hold", "reject"]
    note: str | None = Field(default=None, max_length=4000)
    previous_decision_id: int | None = Field(default=None, ge=0, description="Use 0 for the first decision")


class DecisionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    application_id: int
    decision: str
    note: str | None
    recruiter_name: str | None
    created_at: datetime


@router.get("/{application_id}/decisions", response_model=list[DecisionRead])
def decision_history(application_id: int, db: Session = Depends(get_db)):
    if db.get(Application, application_id) is None:
        raise HTTPException(404, "Application not found")
    return db.scalars(
        select(RecruiterDecision)
        .where(RecruiterDecision.application_id == application_id)
        .order_by(RecruiterDecision.id.desc())
    ).all()


@router.post("/{application_id}/decisions", response_model=DecisionRead, status_code=201)
def record_decision(application_id: int, payload: DecisionCreate, db: Session = Depends(get_db),
                    recruiter: Recruiter = Depends(require_recruiter)):
    job_id = db.scalar(select(Application.job_id).where(Application.id == application_id))
    if job_id is None:
        raise HTTPException(404, "Application not found")
    writable_job(db, job_id)
    # Acquire the application write lock before checking the latest history entry.
    changed = db.execute(
        update(Application)
        .where(Application.id == application_id, Application.status == "active")
        .values(decision_status=payload.decision)
    )
    if not changed.rowcount:
        if db.get(Application, application_id) is None:
            raise HTTPException(404, "Application not found")
        raise HTTPException(409, "This application is inactive.")
    if payload.previous_decision_id is not None:
        latest = db.scalar(select(func.max(RecruiterDecision.id)).where(
            RecruiterDecision.application_id == application_id
        )) or 0
        if latest != payload.previous_decision_id:
            db.rollback()
            raise HTTPException(409, "A decision has already been saved. Refresh to review the latest history.")
    entry = RecruiterDecision(application_id=application_id, decision=payload.decision,
                              note=payload.note or None, recruiter_name=recruiter.username)
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


@router.post("", response_model=ApplicationRead, status_code=status.HTTP_201_CREATED)
def create_application(payload: ApplicationCreate, db: Session = Depends(get_db)) -> Application:
    writable_job(db, payload.job_id)
    candidate = db.get(Candidate, payload.candidate_id, with_for_update=True)
    if candidate is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Candidate not found")

    application = Application(**payload.model_dump())
    db.add(application)
    try:
        db.flush()
        reserve_resume(db, application, candidate.resume_text)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This candidate already has an application for the job",
        ) from exc
    db.refresh(application)
    return application


@router.get("", response_model=list[ApplicationRead])
def list_applications(
    job_id: int | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> list[Application]:
    statement = select(Application).order_by(Application.created_at.desc(), Application.id.desc()).offset(offset).limit(limit)
    if job_id is not None:
        statement = statement.where(Application.job_id == job_id)
    return list(db.scalars(statement).all())
