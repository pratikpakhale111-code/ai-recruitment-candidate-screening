"""Render a short recruiter summary from the same evidence used for scoring."""

import re

from app.services.resume_text import list_text


def _join(names: list[str]) -> str:
    if len(names) < 3:
        return " and ".join(names)
    return ", ".join(names[:-1]) + ", and " + names[-1]


def _number(value: float) -> str:
    words = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five"}
    return words.get(value, f"{value:g}")


def _experience(item: dict) -> str:
    if item["status"] == "unknown":
        return "The profile does not state total years of experience."
    years = item["candidate_years"]
    duration = "one year" if years == 1 else f"{_number(years)} years"
    return f"The candidate reports {duration} of experience."


def _work_example(items: list[dict], selected: dict[str, str]) -> str | None:
    # Preserve the wording of a complete action statement from a cited passage.
    for item in items:
        quotes = [c["quote"] for c in item.get("citations", [])]
        preferred = selected.get(item["criterion"])
        if preferred in quotes:
            quotes.insert(0, preferred)
        for quote in quotes:
            line = re.sub(r"^I ", "", list_text(" ".join(quote.split())))
            if len(line) <= 145 and re.fullmatch(
                r"(Built|Developed|Designed|Implemented|Led|Created|Wrote|Managed|Automated|Delivered|Maintained|Applied|Evaluated) [^.!?]+\.",
                line, re.I,
            ):
                return line[0].lower() + line[1:-1]
    return None


def _skills(items: list[dict], category: str) -> list[dict]:
    return [item for item in items if item.get("category") == category]


def _names(items: list[dict]) -> str:
    names = [item.get("matched_skill", item["criterion"]) for item in items]
    names = [{"AI project": "an AI project", "Automation project": "an automation project",
              "API": "APIs", "Communication": "communication", "Problem-solving": "problem-solving",
              "GitHub link or Portfolio": "a GitHub link or portfolio",
              "Prompt writing or AI API": "prompt writing or AI API use"}.get(name, name)
             if "Similar automation tool" not in name else "workflow automation tools" for name in names]
    if len(names) > 5:
        names = names[:4] + [f"{len(names) - 4} other skills"]
    return _join(names)


def screening_summary(matches: list[dict], gaps: list[dict], evidence: list[dict],
                      selected: dict[str, str] | None = None) -> str:
    parts = []
    skills = [m for m in matches if m["status"] == "matched"]
    demonstrated = [m for m in skills if m.get("evidence_level") == "demonstrated"]
    if demonstrated:
        parts.append(f"The candidate has documented experience with {_names(demonstrated)}.")
        targets = {m["criterion"] for m in demonstrated}
        example = _work_example([e for e in evidence if e["criterion"] in targets], selected or {})
        if example:
            parts.append(f"For example, they {example}.")
    practical = [m for m in skills if m.get("evidence_level") == "practical"]
    if practical:
        parts.append(f"The candidate reports hands-on use of {_names(practical)}.")
    listed = [m for m in skills if m.get("evidence_level") in (None, "listed")]
    if listed:
        parts.append(f"The profile lists {_names(listed)}.")
    for category, label in (("required_skill", "required"), ("preferred_skill", "preferred")):
        missing = _skills(gaps, category)
        if missing:
            parts.append(f"The review found no evidence for {_names(missing)} ({label}).")
    for entry in _skills(evidence, "education"):
        if entry.get("experience_route_met"):
            parts.append("Reported experience meets the alternative to the education requirement.")
        elif entry.get("alternative_years") is not None:
            parts.append(f"Verify either the education requirement or {entry['alternative_years']:g} years of experience.")
        elif entry["degrees"]:
            parts.append(f"The resume mentions {_join(entry['degrees'])}. Verify the education requirement separately.")
        else:
            parts.append("The education requirement needs recruiter review.")
    for entry in _skills(evidence, "internship"):
        if entry.get("date_range"):
            parts.append(f"Internship dates span {entry['months']} calendar months. Confirm the duration.")
        elif entry["needs_review"]:
            parts.append(f"The resume mentions a {entry['months']}-month period that may refer to the internship.")
        else:
            parts.append(f"The resume reports a {entry['months']}-month internship.")
    for item in _skills(matches + gaps, "experience"):
        if item["required_years"] > 0:
            parts.append(_experience(item))
            break
    return " ".join(parts) or "There is insufficient information to assess this application."


def recommendation(matches: list[dict], gaps: list[dict], evidence: list[dict] | None = None,
                   *, legacy: bool = False) -> dict[str, str]:
    """Suggest a review step using only the run's recorded job criteria."""
    experience = next((e for e in _skills(matches + gaps, "experience") if e["required_years"] > 0), None)
    if experience and experience["status"] == "below":
        return {
            "action": "reject",
            "reason": f"The reported experience falls short of the {_number(experience['required_years'])}-year minimum.",
            "follow_up": "Verify the employment dates and confirm the minimum is mandatory before rejecting.",
        }

    required = _skills(matches, "required_skill")
    missing = _skills(gaps, "required_skill")
    if not legacy and not required and len(missing) >= 2 and all(m.get("status") == "missing" for m in missing):
        return {
            "action": "request_evidence",
            "reason": f"The profile provides no supporting evidence for any required skill ({_names(missing)}).",
            "follow_up": "Check the uploaded document and request relevant work examples before shortlisting.",
        }
    limited = [m for m in required if m.get("evidence_level") != "demonstrated"]
    reasons, questions = [], []
    for entry in _skills(evidence or [], "education"):
        if entry.get("alternative_years") is not None and entry.get("needs_review") and entry.get("priority") == "required":
            reasons.append("The alternative qualification needs verification.")
            questions.append(f"Verify either the degree or {entry['alternative_years']:g} years of relevant experience.")
    if missing:
        reasons.append(f"Evidence is missing for {_names(missing)}.")
    if limited:
        reasons.append(f"Specific work examples are needed for {_names(limited)}.")
    if missing:
        if {m["criterion"].casefold() for m in missing} == {"api", "json"}:
            questions.append("Ask the candidate to walk through an API request and explain how to read its JSON response.")
        elif len(missing) == 1 and missing[0]["criterion"].casefold() in {"api", "apis"}:
            questions.append("Ask whether the candidate has used an API and, if so, what data they exchanged.")
        else:
            questions.append(f"Ask about any experience with {_names(missing)} and the candidate’s own contribution.")
    if limited:
        questions.append(f"Request a specific example of {_names(limited)}, including the actions taken and the outcome.")
    if experience and experience["status"] == "unknown":
        if required and not limited and not missing:
            reasons.append("Work examples support all required skills.")
        reasons.append(f"The {_number(experience['required_years'])}-year minimum is unverified.")
        questions.append("Confirm employment dates and total experience.")
    if not required and not missing and not experience and not reasons:
        reasons.append("The job has no mandatory criteria to assess.")
        questions.append("Confirm the essential requirements with the hiring manager.")
    if reasons:
        return {"action": "hold", "reason": " ".join(reasons), "follow_up": " ".join(questions)}

    preferred = [m for m in _skills(matches + gaps, "preferred_skill") if m.get("evidence_level") != "demonstrated"]
    reason = "Work examples support all required skills." if required else ""
    if experience:
        reason = (reason + f" The reported experience meets the {_number(experience['required_years'])}-year minimum.").strip()
    return {
        "action": "advance",
        "reason": reason,
        "follow_up": (f"During the interview, ask about hands-on experience with {_names(preferred)}."
                      if preferred else "Ask the candidate to explain a recent project, their role and its outcome."),
    }
