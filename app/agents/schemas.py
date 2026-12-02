from pydantic import BaseModel, Field


class SkillEvidence(BaseModel):
    skill: str = Field(description="A job-related skill explicitly supported by the source")
    quote: str = Field(description="An exact, short quote copied from the source text")


class JobRequirementsOutput(BaseModel):
    job_title: str | None = Field(default=None, description="Exact job title in the source, or null if unstated")
    location: str | None = Field(default=None, description="Exact work location in the source, or null if unstated")
    required_skills: list[SkillEvidence] = Field(description="Skills stated as required or must-have")
    preferred_skills: list[SkillEvidence] = Field(description="Skills explicitly stated as preferred or nice-to-have")
    min_experience_years: float | None = Field(description="Explicit minimum years required, or null")
    experience_quote: str = Field(description="Exact quote supporting the minimum, or empty if none")


class CandidateProfileOutput(BaseModel):
    skills: list[SkillEvidence] = Field(description="Job-related skills explicitly supported by resume quotes")
    experience_years: float | None = Field(description="Explicit total experience in years, or null")
    experience_quote: str = Field(description="Exact quote supporting total years, or empty if none")


class ScreeningExplanationOutput(BaseModel):
    selections: list[int] = Field(description="IDs of up to five supplied evidence passages, one per skill")
