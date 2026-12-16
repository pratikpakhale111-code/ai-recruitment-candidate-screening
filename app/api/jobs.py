from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.screening_workflow import analyze_job_posting
from app.api.schemas import JobAnalysisRead, JobCreate, JobDescriptionDraftRead, JobRead
from app.db.session import get_db
from app.models import Job
from app.services.job_state import writable_job
from app.services.scoring import unique_criteria

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.post("", response_model=JobRead, status_code=status.HTTP_201_CREATED)
def create_job(payload: JobCreate, db: Session = Depends(get_db)) -> Job:
    job = Job(**payload.model_dump())
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


@router.get("", response_model=list[JobRead])
def list_jobs(
    db: Session = Depends(get_db),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> list[Job]:
    statement = select(Job).order_by(Job.created_at.desc(), Job.id.desc()).offset(offset).limit(limit)
    return list(db.scalars(statement).all())


@router.post(
    "/parse-description",
    response_model=JobDescriptionDraftRead,
    summary="Paste a job posting and extract a reviewable draft",
)
def parse_job_description(
    raw_text: Annotated[
        str,
        Body(
            min_length=20,
            max_length=30_000,
            media_type="text/plain",
            description="Paste the full job posting as plain text.",
        ),
    ],
) -> JobDescriptionDraftRead:
    return JobDescriptionDraftRead(**analyze_job_posting(raw_text))


@router.get("/{job_id}", response_model=JobRead)
def get_job(job_id: int, db: Session = Depends(get_db)) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return job


@router.patch("/{job_id}/status", response_model=JobRead)
def change_job_status(job_id: int, status: Annotated[Literal["open", "archived"], Body(embed=True)],
                      db: Session = Depends(get_db)) -> Job:
    job = db.scalar(select(Job).where(Job.id == job_id).with_for_update())
    if job is None:
        raise HTTPException(404, "Job not found")
    job.status = status
    db.commit()
    return job


class ReviewedRequirements(BaseModel):
    required_skills: list[str] = Field(max_length=100)
    preferred_skills: list[str] = Field(max_length=100)
    min_experience_years: float | None = Field(ge=0, le=80)


@router.patch("/{job_id}/requirements", response_model=JobRead)
def save_requirements(job_id: int, payload: ReviewedRequirements, db: Session = Depends(get_db)) -> Job:
    """Apply a reviewed draft to future runs without changing any past results."""
    job = writable_job(db, job_id)
    required = unique_criteria(payload.required_skills)
    preferred = unique_criteria(payload.preferred_skills, exclude=required)
    if not (required or preferred or payload.min_experience_years):
        raise HTTPException(422, "Add at least one skill or a positive experience minimum.")
    job.required_skills, job.preferred_skills = required, preferred
    job.min_experience_years = payload.min_experience_years
    db.commit()
    return job


@router.post("/{job_id}/analyze", response_model=JobAnalysisRead)
def analyze_job(job_id: int, db: Session = Depends(get_db)) -> JobAnalysisRead:
    job = writable_job(db, job_id)

    analysis = analyze_job_posting(job.description)
    # Never expand a reviewed choice into separate criteria on subsequent calls.
    if not job.required_skills and not job.preferred_skills:
        job.required_skills = analysis["required_skills"]
        job.preferred_skills = analysis["preferred_skills"]
    if job.min_experience_years is None:
        job.min_experience_years = analysis["min_experience_years"]

    db.commit()
    return JobAnalysisRead(
        job_id=job.id,
        required_skills=job.required_skills,
        preferred_skills=job.preferred_skills,
        skill_evidence=analysis["skill_evidence"],
        min_experience_years=job.min_experience_years,
        experience_evidence=analysis["experience_evidence"],
        education_requirements=analysis["education_requirements"],
        analyzer=analysis["analyzer"],
    )
