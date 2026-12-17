from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.agents.screening_workflow import get_screening_workflow, initial_screening_state
from app.db.session import get_db
from app.api.applications import DecisionRead
from app.models import Application, Job, ScreeningResult, ScreeningRun
from app.services.scoring import BASE_WEIGHTS, RUBRIC_VERSION
from app.services.interview import interview_focus, interview_guide
from app.services.llm_cache import cache_available
from app.services.job_state import writable_job
from app.services.screening_summary import recommendation, screening_summary

router = APIRouter(tags=["screening"])


@router.get("/cache/status")
def cache_status():
    return {"redis_available": cache_available()}


@router.post("/screening-runs/{run_id}/applications/{application_id}/questions")
def questions(run_id: int, application_id: int, db: Session = Depends(get_db)):
    result = db.scalar(select(ScreeningResult).join(ScreeningResult.application).where(
        ScreeningResult.screening_run_id == run_id, ScreeningResult.application_id == application_id,
        Application.status == "active",
    ).with_for_update(of=ScreeningResult))
    if result is None:
        raise HTTPException(404, "No screening result for this application in this run.")
    run = result.screening_run
    focus = run.criteria_snapshot.get("interview_focus")
    if focus is None:
        focus = interview_focus(run.job.title, run.job.description)
    return interview_guide(result.matches, result.gaps, application_id=application_id, focus=focus)


class ReviewSuggestion(BaseModel):
    action: Literal["advance", "hold", "reject", "request_evidence"]
    reason: str
    follow_up: str


class ScreeningCandidateRead(BaseModel):
    application_id: int
    candidate_id: int
    candidate_name: str
    rank: int | None
    suitability_score: float | None
    provisional_score: float | None = None
    profile_source: str | None = None
    explanation_source: str | None = None
    category_scores: dict[str, float | None]
    matches: list[dict[str, Any]]
    gaps: list[dict[str, Any]]
    evidence: list[dict[str, Any]]
    explanation: str

    recommendation: ReviewSuggestion


class ScreeningRunRead(BaseModel):
    id: int
    job_id: int
    status: str
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    weights: dict[str, float]
    rubric_version: str | None
    analysis_mode: str
    job_source: str | None = None
    analysis_notice: str | None = None
    llm_status: str
    results: list[ScreeningCandidateRead]
    notice: str = "Screening scores support recruiter review; they do not make hiring decisions."


def _run_response(db: Session, run: ScreeningRun) -> ScreeningRunRead:
    results = db.scalars(
        select(ScreeningResult)
        .where(ScreeningResult.screening_run_id == run.id)
        .options(joinedload(ScreeningResult.application).joinedload(Application.candidate))
        .order_by(ScreeningResult.rank.is_(None), ScreeningResult.rank, ScreeningResult.id)
    ).all()
    response_results = []
    for result in results:
        metadata = next((item for item in result.matches if item.get("status") == "category_scores"), {})
        matches = [item for item in result.matches if item.get("status") != "category_scores"]
        response_results.append(ScreeningCandidateRead(
            application_id=result.application_id,
            candidate_id=result.application.candidate_id,
            candidate_name=result.application.candidate.full_name,
            rank=result.rank,
            suitability_score=result.suitability_score,
            provisional_score=metadata.get("provisional_score"),
            profile_source=metadata.get("profile_source"),
            explanation_source=metadata.get("explanation_source"),
            category_scores=metadata.get("category_scores", {}),
            recommendation=metadata.get("recommendation") or recommendation(matches, result.gaps, legacy=True),
            matches=matches,
            gaps=result.gaps,
            evidence=result.evidence,
            explanation=result.explanation or "",
        ))
    analysis_mode = run.criteria_snapshot.get("analysis_mode", "keyword_baseline")
    analysis_notice = {
        "keyword_baseline": "This screening used the keyword baseline. No LLM analysis was used.",
        "mixed_fallback": "Some steps used rules or saved profile data. Check each profile’s analysis details.",
    }.get(analysis_mode)
    return ScreeningRunRead(
        id=run.id,
        job_id=run.job_id,
        status=run.status,
        created_at=run.created_at,
        started_at=run.started_at,
        completed_at=run.completed_at,
        weights=run.criteria_snapshot.get("weights", BASE_WEIGHTS),
        rubric_version=run.criteria_snapshot.get("rubric_version"),
        analysis_mode=analysis_mode,
        job_source=run.criteria_snapshot.get("job_source"),
        analysis_notice=analysis_notice,
        llm_status=run.criteria_snapshot.get("llm_status", "unknown"),
        results=response_results,
    )


@router.post("/jobs/{job_id}/screen", response_model=ScreeningRunRead, status_code=status.HTTP_201_CREATED)
def screen_job(job_id: int, db: Session = Depends(get_db)) -> ScreeningRunRead:
    job = writable_job(db, job_id)

    applications = db.scalars(
        select(Application)
        .where(Application.job_id == job_id, Application.status == "active")
        .options(joinedload(Application.candidate))
        .order_by(Application.id)
    ).unique().all()
    if not applications:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Add at least one candidate application first")

    run_started_at = datetime.now(timezone.utc)
    workflow_input = initial_screening_state(
        job={
            "id": job.id,
            "title": job.title,
            "description": job.description,
            "required_skills": job.required_skills or [],
            "preferred_skills": job.preferred_skills or [],
            "min_experience_years": job.min_experience_years,
        },
        candidates=[
            {
                "application_id": application.id,
                "candidate_id": application.candidate_id,
                "candidate_name": application.candidate.full_name,
                "skills": application.candidate.skills or [],
                "experience_years": application.candidate.experience_years,
                "experience_summary": application.candidate.experience_summary,
                "resume_text": application.candidate.resume_text or "",
            }
            for application in applications
        ],
    )
    workflow_result = get_screening_workflow().invoke(workflow_input)
    job_analysis = workflow_result["job_analysis"]
    if not any(job_analysis[key] for key in ("required_skills", "preferred_skills", "min_experience_years")):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No supported screening criteria were found. Add job skills or experience requirements first.",
        )

    # Freeze the first successful extraction for description-only jobs in
    # the same transaction as the run. Later changes require explicit review.
    if job_analysis["source"] != "saved_requirements":
        job.required_skills = job_analysis["required_skills"]
        job.preferred_skills = job_analysis["preferred_skills"]
        job.min_experience_years = job_analysis["min_experience_years"]

    candidate_analyses = {
        analysis["candidate_id"]: analysis for analysis in workflow_result["candidate_analyses"]
    }
    for application in applications:
        candidate = application.candidate
        analysis = candidate_analyses[candidate.id]
        candidate.skills = analysis["skills"]
        if candidate.experience_years is None:
            candidate.experience_years = analysis["experience_years"]
        if not candidate.experience_summary:
            candidate.experience_summary = analysis["experience_summary"]

    run = ScreeningRun(
        job_id=job_id,
        status="running",
        criteria_snapshot={
            "summary_version": 2,
            "interview_focus": interview_focus(job.title, job.description),
            "education_requirements": job_analysis.get("education_requirements", []),
            "required_skills": job_analysis["required_skills"],
            "preferred_skills": job_analysis["preferred_skills"],
            "min_experience_years": job_analysis["min_experience_years"],
            "weights": BASE_WEIGHTS,
            "rubric_version": RUBRIC_VERSION,
            "analysis_mode": workflow_result["analysis_mode"],
            "job_source": job_analysis["source"],
            "llm_status": workflow_result["llm_status"],
            "llm_successes": workflow_result["llm_successes"],
            "fallback_count": workflow_result["fallback_count"],
        },
        started_at=run_started_at,
    )
    db.add(run)
    db.flush()

    for score in workflow_result["results"]:
        category_scores = score["category_scores"]
        metadata = {"status": "category_scores", "category_scores": category_scores,
                    "provisional_score": score["provisional_score"],
                    "recommendation": recommendation(score["matches"], score["gaps"], score["evidence"]),
                    "profile_source": score["candidate_analysis"]["source"],
                    "explanation_source": score["explanation_source"]}
        stored_matches = [metadata, *score["matches"]]
        db.add(
            ScreeningResult(
                screening_run_id=run.id,
                application_id=score["application_id"],
                rank=score["rank"],
                suitability_score=score["suitability_score"],
                matches=stored_matches,
                gaps=score["gaps"],
                evidence=score["evidence"],
                explanation=score["explanation"],
            )
        )

    run.status = "completed"
    run.completed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(run)
    return _run_response(db, run)


@router.get("/screening-runs/{run_id}", response_model=ScreeningRunRead)
def get_screening_run(run_id: int, db: Session = Depends(get_db)) -> ScreeningRunRead:
    run = db.get(ScreeningRun, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Screening run not found")
    return _run_response(db, run)


@router.get("/jobs/{job_id}/review")
def review_job(job_id: int, db: Session = Depends(get_db)):
    """Return all active applicants, including those added since the last screening."""
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    run = db.scalar(
        select(ScreeningRun)
        .where(ScreeningRun.job_id == job_id, ScreeningRun.status == "completed")
        .order_by(ScreeningRun.id.desc()).limit(1)
    )
    applications = db.scalars(
        select(Application).options(joinedload(Application.candidate), selectinload(Application.decisions))
        .where(Application.job_id == job_id, Application.status == "active")
        .order_by(Application.id)
    ).all()
    review = _run_response(db, run) if run else None
    if review and run.criteria_snapshot.get("summary_version") != 2:
        for result in review.results:
            result.explanation = screening_summary(result.matches, result.gaps, result.evidence)
    return {
        "job_status": job.status,
        "requirements_changed": bool(run and (job.required_skills or job.preferred_skills or job.min_experience_years) and (
            job.required_skills != run.criteria_snapshot.get("required_skills")
            or job.preferred_skills != run.criteria_snapshot.get("preferred_skills")
            or (job.min_experience_years or 0) != (run.criteria_snapshot.get("min_experience_years") or 0)
        )),
        "run": review,
        "current_rubric_version": RUBRIC_VERSION,
        "applications": [
            {
                "id": item.id,
                "candidate_id": item.candidate_id,
                "name": item.candidate.full_name,
                "email": item.candidate.email,
                "decision": item.decision_status,
                "history": [DecisionRead.model_validate(entry) for entry in
                            sorted(item.decisions, key=lambda entry: entry.id, reverse=True)],
            }
            for item in applications
        ],
    }
