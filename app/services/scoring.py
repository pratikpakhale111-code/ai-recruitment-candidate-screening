from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from app.models import Candidate, Job
from app.services.criteria import alternatives
from app.services.qualifications import education_evidence, project_evidence
from app.services.profile_analyzer import (
    SKILL_ALIASES, SKILL_CREDIT, candidate_contribution_text, evidence_level,
    extract_skill_evidence, internship_durations,
)

RUBRIC_VERSION = "1.7"
BASE_WEIGHTS = {
    "required_skills": 0.60,
    "preferred_skills": 0.20,
    "experience": 0.20,
}

_SKILL_NAMES = {
    alias.casefold(): canonical.casefold()
    for canonical, aliases in SKILL_ALIASES.items()
    for alias in (canonical, *aliases)
}


def competition_ranks(scores: Iterable[float | None]) -> dict[float, int]:
    """Ties share their first position. Unknown scores stay unranked."""
    ranked = sorted((score for score in scores if score is not None), reverse=True)
    ranks = {}
    for position, score in enumerate(ranked, 1):
        ranks.setdefault(score, position)
    return ranks


def _normalize_skill(value: str) -> str:
    normalized = value.strip().casefold()
    return _SKILL_NAMES.get(normalized, normalized)


def unique_criteria(criteria: list[str], exclude: list[str] | None = None) -> list[str]:
    def signature(skill):
        return frozenset(_normalize_skill(option) for option in alternatives(skill))

    seen = {signature(skill) for skill in exclude or []}
    result = []
    for skill in criteria:
        key = signature(skill)
        if key and key not in seen:
            result.append(skill.strip())
            seen.add(key)
    return result


# One-way relationships. Generic API experience does not establish use of an AI API.
_RELATED = {
    "api": ("REST API", "AI API", "GraphQL"),
    "portfolio": ("Design Portfolio",),
    "similar automation tool": ("Workato", "Pipedream", "IFTTT"),
    "github": ("GitHub link",),
}


def _best_evidence(criterion, candidate_skills, resume_evidence):
    best = None
    for option in alternatives(criterion):
        for skill in (option, *_RELATED.get(_normalize_skill(option), ())):
            key = _normalize_skill(skill)
            if key not in candidate_skills:
                continue
            snippets = resume_evidence.get(key, [])
            level = max((evidence_level(q) for q in snippets), key=SKILL_CREDIT.get, default="listed")
            if best is None or SKILL_CREDIT[level] > SKILL_CREDIT[best[1]]:
                best = skill, level, snippets
    return best


def _score_skill_group(
    criteria: list[str],
    category: str,
    candidate_skills: set[str],
    has_profile_data: bool,
    resume_evidence: dict[str, list[str]],
) -> tuple[float | None, list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    if not criteria:
        return None, [], [], []

    matched: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    known_count = 0
    for criterion in criteria:
        if not has_profile_data:
            missing.append({"criterion": criterion, "category": category, "status": "unknown"})
            continue

        known_count += 1
        best = _best_evidence(criterion, candidate_skills, resume_evidence)
        if best:
            skill, level, snippets = best
            match = {"criterion": criterion, "category": category, "status": "matched",
                     "matched_skill": skill, "alternatives": alternatives(criterion),
                     "evidence_level": level, "credit": SKILL_CREDIT[level]}
            matched.append(match)
            evidence.append(
                {
                    **match,
                    "source": "resume" if snippets else "candidate_profile",
                    "snippets": snippets,
                }
            )
        else:
            missing.append({"criterion": criterion, "category": category, "status": "missing"})

    score = sum(item["credit"] for item in matched) / known_count if known_count else None
    return score, matched, missing, evidence


def score_candidate(
    job: Job,
    candidate: Candidate,
    skill_evidence: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    # A previous screening may have cached labels that no longer pass grounding.
    candidate_skills = (set() if candidate.resume_text else
                        {_normalize_skill(skill) for skill in (candidate.skills or [])})
    resume_evidence: dict[str, list[str]] = {}
    if skill_evidence is None:
        contribution = candidate_contribution_text(candidate.resume_text or "")
        skill_evidence = extract_skill_evidence(contribution, prioritize_work=True) + project_evidence(contribution)
    for item in skill_evidence:
        normalized = _normalize_skill(item.get("skill", ""))
        quotes = item.get("evidence", [])
        if normalized and quotes:
            resume_evidence[normalized] = list(dict.fromkeys(resume_evidence.get(normalized, []) + quotes))
    candidate_skills.update(resume_evidence)
    has_profile_data = bool(candidate_skills or candidate.resume_text)

    # Old, reviewed jobs may still have a generic "Prototyping" criterion.
    # UI work alone does not demonstrate an ML prototype (or vice versa).
    requirements = {_normalize_skill(option) for criterion in job.required_skills or []
                    for option in alternatives(criterion)}
    if "prototyping" in candidate_skills:
        model_skills = {"machine learning", "deep learning", "pytorch", "tensorflow"}
        design_skills = {"ui/ux design", "figma", "user-centered design"}
        model_role = bool(requirements & model_skills)
        design_role = bool(requirements & design_skills)
        if model_role != design_role:
            unrelated = (r"\b(?:ui|ux|wireframes?|figma|responsive|interface)\b" if model_role else
                         r"\b(?:ml|machine learning|tensorflow|pytorch|predictive models?)\b")
            snippets = resume_evidence.get("prototyping", [])
            relevant = [s for s in snippets if not re.search(unrelated, s, re.I)]
            if len(relevant) < len(snippets):
                # A one-word model quote must not undo a more specific exclusion.
                relevant = [s for s in relevant if s.casefold() not in {"prototyping", "prototypes"}]
            if snippets and not relevant:
                candidate_skills.discard("prototyping")
            resume_evidence["prototyping"] = relevant

    required_score, required_matches, required_gaps, required_evidence = _score_skill_group(
        job.required_skills or [], "required_skill", candidate_skills, has_profile_data, resume_evidence
    )
    preferred_score, preferred_matches, preferred_gaps, preferred_evidence = _score_skill_group(
        job.preferred_skills or [], "preferred_skill", candidate_skills, has_profile_data, resume_evidence
    )

    category_scores: dict[str, float | None] = {
        "required_skills": round(required_score, 1) if required_score is not None else None,
        "preferred_skills": round(preferred_score, 1) if preferred_score is not None else None,
        "experience": None,
    }
    matches = required_matches + preferred_matches
    gaps = required_gaps + preferred_gaps
    evidence = required_evidence + preferred_evidence
    qualifications = education_evidence(candidate.resume_text or "")
    for requirement in getattr(job, "education_requirements", []):
        found = [row for row in qualifications if row["degree"] in requirement["degrees"]]
        alternative = requirement.get("alternative_years")
        via_experience = (alternative is not None and candidate.experience_years is not None
                          and candidate.experience_years >= alternative)
        evidence.append({
            "category": "education", "criterion": "Education", "status": "review",
            "requirement": requirement["quote"], "priority": requirement["category"],
            "degrees": [row["degree"] for row in found], "needs_review": not via_experience,
            "alternative_years": alternative, "experience_route_met": via_experience,
            "source": "resume", "snippets": [quote for row in (found or qualifications) for quote in row["evidence"]],
        })
    for internship in internship_durations(candidate.resume_text or ""):
        evidence.append({
            "criterion": "internship_duration", "category": "internship", "status": "reported",
            "months": internship["months"], "needs_review": internship["needs_review"],
            "date_range": internship.get("date_range"),
            "source": "resume", "snippets": internship["evidence"],
        })

    experience_score: float | None = None
    required_years = job.min_experience_years or None
    candidate_years = candidate.experience_years
    if required_years is not None:
        if candidate_years is None:
            gaps.append(
                {
                    "criterion": "experience_years",
                    "category": "experience",
                    "status": "unknown",
                    "review_required": True,
                    "required_years": required_years,
                }
            )
            evidence.append(
                {
                    "criterion": "experience_years",
                    "category": "experience",
                    "status": "unknown",
                    "source": "resume" if candidate.resume_text else "candidate_profile",
                    "snippets": [],
                }
            )
        else:
            experience_score = min(candidate_years / required_years, 1.0) * 100.0
            experience_status = "meets" if candidate_years >= required_years else "below"
            experience_results = matches if experience_status == "meets" else gaps
            experience_results.append(
                {
                    "criterion": "experience_years",
                    "category": "experience",
                    "status": experience_status,
                    "candidate_years": candidate_years,
                    "required_years": required_years,
                }
            )
            evidence.append(
                {
                    "criterion": "experience_years",
                    "category": "experience",
                    "status": experience_status,
                    "source": "resume" if candidate.experience_summary else "candidate_profile",
                    "snippets": [candidate.experience_summary] if candidate.experience_summary else [],
                }
            )
    category_scores["experience"] = round(experience_score, 1) if experience_score is not None else None

    available_categories = [
        (category, BASE_WEIGHTS[category], score)
        for category, score in (
            ("required_skills", required_score),
            ("preferred_skills", preferred_score),
            ("experience", experience_score),
        )
        if score is not None
    ]
    total_weight = sum(weight for _, weight, _ in available_categories)
    suitability_score = (
        round(sum(weight * score for _, weight, score in available_categories) / total_weight, 1)
        if total_weight
        else None
    )
    provisional_score = None
    if required_years and candidate_years is None:
        provisional_score, suitability_score = suitability_score, None

    summary_parts = []
    for label, criteria, score in (
        ("required skills", job.required_skills or [], required_score),
        ("preferred skills", job.preferred_skills or [], preferred_score),
    ):
        if criteria:
            category = "required_skill" if label == "required skills" else "preferred_skill"
            matched_count = sum(
                1 for item in matches if item["category"] == category and item["status"] == "matched"
            )
            summary_parts.append(f"{label.title()}: {matched_count}/{len(criteria)} matched")
    if required_years is not None:
        summary_parts.append(
            f"Experience: candidate states {candidate_years:g} years against {required_years:g} required"
            if candidate_years is not None
            else f"Experience: {required_years:g} years required; candidate experience is not stated"
        )
    if provisional_score is not None:
        summary_parts.append("Overall score pending verification of experience")
    elif suitability_score is None:
        summary_parts.append("Insufficient candidate data for a numeric score")
    else:
        summary_parts.append("Only criteria with available candidate data were included in the score")

    return {
        "suitability_score": suitability_score,
        "provisional_score": provisional_score,
        "category_scores": category_scores,
        "matches": matches,
        "gaps": gaps,
        "evidence": evidence,
        "explanation": ". ".join(summary_parts) + ".",
    }
