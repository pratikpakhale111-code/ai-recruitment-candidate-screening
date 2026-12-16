"""Preview and confirm permanent changes to the shared recruiter workspace."""
from hashlib import sha256
import json
from itertools import groupby
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, load_only

from app.db.session import get_db
from app.models import Application, Candidate, Job, RecruiterDecision, ScreeningResult, ScreeningRun
from app.models.entities import ResumeFingerprint, ResumePDF, ResumeUploadRequest
from app.services.llm_cache import invalidate
from app.services.scoring import competition_ranks

router = APIRouter(tags=["record management"])
Resource = Literal["jobs", "candidates", "applications"]
_models = {"jobs": Job, "candidates": Candidate, "applications": Application}


def _applications(resource: Resource, record_id: int):
    column = {"jobs": Application.job_id, "candidates": Application.candidate_id,
              "applications": Application.id}[resource]
    return select(Application).where(column == record_id).order_by(Application.id)


def _lock(db: Session, resource: Resource, record_id: int):
    # SQLite ignores FOR UPDATE. Reserve its write lock before checking the preview.
    if db.get_bind().dialect.name == "sqlite":
        connection = db.connection()
        if not connection.connection.driver_connection.in_transaction:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
    # Lock jobs in a consistent order, then the candidate, as in application creation.
    linked = _applications(resource, record_id).with_only_columns(Application.job_id)
    where = Job.id == record_id if resource == "jobs" else Job.id.in_(linked)
    db.scalars(select(Job.id).where(where).order_by(Job.id).with_for_update()).all()
    if resource == "candidates":
        db.scalar(select(Candidate.id).where(Candidate.id == record_id).with_for_update())


def _preview(db: Session, resource: Resource, record_id: int):
    record = db.get(_models[resource], record_id)
    if record is None:
        raise HTTPException(404, "Record no longer exists. Refresh the dashboard.")
    apps = db.scalars(_applications(resource, record_id)).all()
    app_ids = [item.id for item in apps]
    results = db.execute(select(ScreeningResult.id, ScreeningResult.screening_run_id)
                         .where(ScreeningResult.application_id.in_(app_ids))
                         .order_by(ScreeningResult.id)).all()
    decisions = db.scalars(select(RecruiterDecision.id).where(RecruiterDecision.application_id.in_(app_ids))
                           .order_by(RecruiterDecision.id)).all()
    runs = db.scalars(select(ScreeningRun.id).where(ScreeningRun.job_id == record_id)
                      .order_by(ScreeningRun.id)).all() if resource == "jobs" else []
    pdf = resource == "candidates" and db.scalar(
        select(ResumePDF.candidate_id).where(ResumePDF.candidate_id == record_id)) is not None
    if resource == "applications":
        label = f"{record.candidate.full_name} (#{record.candidate_id}) from {record.job.title} (#{record.job_id})"
    elif resource == "jobs":
        label = f"{record.title} (#{record.id})"
    else:
        label = f"{record.full_name} (#{record.id})"
    # Bind confirmation to the actual rows, not just counts, even if IDs are reused.
    snapshot = [resource, record_id, label, record.created_at, getattr(record, "status", None),
                [(a.id, a.job_id, a.candidate_id, a.created_at) for a in apps],
                [tuple(row) for row in results], decisions, runs, pdf]
    token = sha256(json.dumps(snapshot, default=str).encode()).hexdigest()
    return {
        "label": label, "confirmation": token, "applications": len(apps),
        "screening_results": len(results), "decisions": len(decisions),
        "screening_runs": len(runs), "pdfs": int(pdf),
    }, app_ids, sorted({row.screening_run_id for row in results})


@router.get("/{resource}/{record_id}/deletion-preview")
def preview_removal(resource: Resource, record_id: int, db: Session = Depends(get_db)):
    """Inspect the affected records and get the confirmation for DELETE."""
    preview, _, _ = _preview(db, resource, record_id)
    return preview


def _rerank(db: Session, run_ids: list[int]):
    if not run_ids:
        return
    # Do not load full resume excerpts and summaries for every historical result.
    rows = db.scalars(select(ScreeningResult).where(ScreeningResult.screening_run_id.in_(run_ids))
                      .options(load_only(ScreeningResult.screening_run_id, ScreeningResult.suitability_score,
                                         ScreeningResult.rank))
                      .order_by(ScreeningResult.screening_run_id))
    for _, group in groupby(rows, key=lambda row: row.screening_run_id):
        remaining = list(group)
        ranks = competition_ranks(row.suitability_score for row in remaining)
        for row in remaining:
            row.rank = ranks.get(row.suitability_score)


@router.delete("/{resource}/{record_id}")
def remove_record(resource: Resource, record_id: int,
                  confirmation: str = Header(alias="X-Deletion-Confirmation"),
                  db: Session = Depends(get_db)):
    """Permanently remove the previewed record. Supply the preview's confirmation header."""
    _lock(db, resource, record_id)
    preview, app_ids, run_ids = _preview(db, resource, record_id)
    if preview["confirmation"] != confirmation:
        raise HTTPException(409, "The affected records changed. Refresh and review the deletion again.")

    # Explicit child cleanup also covers older SQLite installations without FK enforcement.
    scopes = []
    if app_ids:
        for model in (ResumeUploadRequest, ResumeFingerprint, RecruiterDecision, ScreeningResult):
            db.execute(delete(model).where(model.application_id.in_(app_ids)))
        db.execute(delete(Application).where(Application.id.in_(app_ids)))
        scopes.extend(f"{stage}:{key}" for key in app_ids for stage in ("explanation", "questions"))
    if resource == "jobs":
        db.execute(delete(ScreeningRun).where(ScreeningRun.job_id == record_id))
        db.execute(delete(Job).where(Job.id == record_id))
        scopes.append(f"job:{record_id}")
    else:
        if resource == "candidates":
            db.execute(delete(ResumePDF).where(ResumePDF.candidate_id == record_id))
            db.execute(delete(Candidate).where(Candidate.id == record_id))
            scopes.append(f"candidate:{record_id}")
        _rerank(db, run_ids)
    db.commit()
    return {"deleted": True, "cache_cleared": invalidate(scopes)}
