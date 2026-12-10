"""Prepare a new single-workspace demo before the web server starts."""
import os
import secrets

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import Credentials, Recruiter, hash_password
from app.db.session import SessionLocal, init_db
from app.models import Application, Candidate, Job


def prepare(db: Session) -> None:
    if db.scalar(select(Recruiter.id).limit(1)) is None:
        try:
            credentials = Credentials(username=os.getenv("RECRUITER_USERNAME", ""),
                                      password=os.getenv("RECRUITER_PASSWORD", ""))
        except ValidationError:
            raise SystemExit("Set RECRUITER_USERNAME (3–80 valid characters) and RECRUITER_PASSWORD (12–200 characters).")
        db.add(Recruiter(username=credentials.username.lower(), password_hash=hash_password(
            credentials.password.get_secret_value(), secrets.token_hex(16))))

    if db.scalar(select(Job.id).limit(1)) is None:
        job = Job(title="Backend Developer (demo)", required_skills=["Python", "SQL"],
                  preferred_skills=["Docker"], min_experience_years=2,
                  description="Build and test backend services using Python and SQL. Docker is preferred. Minimum two years of experience.")
        for name, skills, text in [
            ("Demo Applicant A", ["Python", "SQL", "Docker"],
             "Backend developer with 3 years of experience.\nDeveloped a Python service for processing returns.\nWrote SQL queries for monthly reports.\nBuilt a Docker image for deployment."),
            ("Demo Applicant B", ["SQL"],
             "Wrote SQL queries to reconcile warehouse orders.\nDocumented the checks for the operations team."),
        ]:
            candidate = Candidate(full_name=name, skills=skills, resume_text=text)
            db.add(Application(job=job, candidate=candidate))
    db.commit()


if __name__ == "__main__":
    init_db()
    with SessionLocal() as session:
        prepare(session)
