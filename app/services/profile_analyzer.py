from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

SKILL_ALIASES: dict[str, tuple[str, ...]] = {
    "Python": ("python", "python programming"),
    "FastAPI": ("fastapi", "fast api"),
    "Django": ("django",),
    "Flask": ("flask",),
    "Product Management": ("product management", "product manager", "product lifecycle"),
    "Analytical Skills": ("analytical skills", "analytical skill"),
    "Stakeholder Management": ("stakeholder management", "stakeholder relationships"),
    "Communication": ("communication", "communications"),
    "Presentation Skills": ("presentation skills", "presentation"),
    "Technical Requirements": ("technical requirements", "technical requirement"),
    "B2B SaaS": ("b2b saas",),
    "FinTech": ("fintech", "financial technology"),
    "Backend Development": (
        "backend development",
        "back-end development",
        "back end development",
        "backend developer",
        "back-end developer",
        "back end developer",
        "backend engineer",
        "back-end engineer",
        "back end engineer",
        "server-side development",
        "server side development",
    ),
    "Design Portfolio": ("design portfolio", "portfolio"),
    "UI/UX Design": ("ui/ux design", "ui/ux", "user interface design", "user experience design"),
    "Web Applications": (
        "web application",
        "web applications",
        "web app",
        "web apps",
        "web and mobile applications",
    ),
    "Mobile Applications": ("mobile application", "mobile applications", "mobile app", "mobile apps"),
    "User-Centered Design": ("user-centered design", "user centred design", "user-centered design principles"),
    "Typography": ("typography",),
    "Color Theory": ("color theory", "colour theory"),
    "Responsive Design": ("responsive design",),
    "User Interviews": ("user interview", "user interviews"),
    "Design Insight Translation": ("translating insights into actionable design solutions",),
    "Figma": ("figma",),
    "Auto Layout": ("auto-layout", "auto layout"),
    "Design Components": ("design components", "components"),
    "Prototyping": ("prototyping", "prototypes"),
    "HTML": ("html",),
    "CSS": ("css",),
    "Frontend Development": ("frontend development", "front-end development", "front end development"),
    "Motion Design": ("motion design",),
    "Micro-interactions": ("micro-interaction", "micro-interactions"),
    "After Effects": ("after effects",),
    "Principle": ("principle",),
    "Accessibility": ("accessibility", "wcag"),
    "Inclusive Design": ("inclusive design",),
    "Java": ("java",),
    "JavaScript": ("javascript",),
    "Spring Boot": ("spring boot", "springboot"),
    "TypeScript": ("typescript",),
    "C++": ("c++",),
    "C#": ("c#",),
    "SQL": ("sql",),
    "PostgreSQL": ("postgresql", "postgres"),
    "MySQL": ("mysql",),
    "MongoDB": ("mongodb", "mongo db"),
    "Mixpanel": ("mixpanel",),
    "Google Analytics": ("google analytics", "ga4"),
    "Microservices": ("microservices", "microservice"),
    "Apache Kafka": ("apache kafka", "kafka"),
    "API": ("api", "apis"),
    "Redis": ("redis",),
    "React": ("react",),
    "Node.js": ("node.js", "node js"),
    "REST API": ("rest api", "rest apis"),
    "GraphQL": ("graphql",),
    "Git": ("git",),
    "GitHub": ("github",),
    "Linux": ("linux",),
    "Docker": ("docker",),
    "Kubernetes": ("kubernetes",),
    "AWS": ("aws", "amazon web services"),
    "Azure": ("azure",),
    "Google Cloud": ("google cloud", "gcp"),
    "Machine Learning": ("machine learning",),
    "Natural Language Processing": ("natural language processing", "nlp"),
    "Retrieval-Augmented Generation": ("retrieval-augmented generation", "rag"),
    "LangChain": ("langchain",),
    "LangGraph": ("langgraph",),
    "PyTorch": ("pytorch",),
    "TensorFlow": ("tensorflow",),
    "scikit-learn": ("scikit-learn", "sklearn"),
    "pandas": ("pandas",),
    "NumPy": ("numpy",),
    "Excel": ("excel",),
    "Power BI": ("power bi",),
    "Tableau": ("tableau",),
    "Agile": ("agile",),
    "Scrum": ("scrum",),
    "CI/CD": ("ci/cd", "continuous integration", "continuous delivery"),
}

PREFERRED_CUES = ("preferred", "nice to have", "bonus", "desirable", "a plus")
PRODUCT_FEATURE_PATTERN = re.compile(
    r"\b(?:implemented|built|developed)\s+(?:an?\s+)?product management\s+"
    r"(?:and order tracking|feature|module|system|tool)\b", re.IGNORECASE
)
EXPERIENCE_PATTERN = re.compile(
    r"(?<!\d)(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)\s*(?:of\s+)?(?:professional\s+)?experience\b",
    re.IGNORECASE,
)
MINIMUM_EXPERIENCE_PATTERN = re.compile(
    r"\b(?:minimum|min\.?|required)\s+(?:of\s+)?(?:experience(?:\s+of)?\s*)?[:*_\s-]*"
    r"(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)\b",
    re.IGNORECASE,
)
JOB_TITLE_LABEL_PATTERN = re.compile(
    r"^\s*[-•]?\s*(?:\*\*|__)?\s*(?:job\s+title|position|role)\s*[:\-]"
    r"\s*(?:\*\*|__)?\s*(.+?)\s*$",
    re.IGNORECASE | re.MULTILINE,
)
LOCATION_LABEL_PATTERN = re.compile(
    r"^\s*[-•]?\s*(?:\*\*|__)?\s*(?:work\s+)?location\s*[:\-]"
    r"\s*(?:\*\*|__)?\s*(.+?)\s*$",
    re.IGNORECASE | re.MULTILINE,
)
NON_TITLE_HEADINGS = {
    "about the job",
    "about the role",
    "job description",
    "job overview",
    "overview",
    "responsibilities",
    "requirements",
}
REQUIRED_SECTION_CUES = ("required", "must-have", "must have", "mandatory")
PREFERRED_SECTION_CUES = ("preferred", "nice to have", "bonus", "desirable")
OTHER_SECTION_HEADINGS = (
    "about the role",
    "about the job",
    "responsibilities",
    "key responsibilities",
    "what you will do",
    "what you'll do",
    "company overview",
)


def _evidence_snippet(text: str, start: int, end: int, max_length: int = 280) -> str:
    left = max(text.rfind(delimiter, 0, start) for delimiter in ("\n", ".", ";")) + 1
    right_candidates = [position for delimiter in ("\n", ".", ";") if (position := text.find(delimiter, end)) >= 0]
    right = min(right_candidates) if right_candidates else len(text)
    snippet = " ".join(text[left:right].split())
    if len(snippet) <= max_length:
        return snippet

    match_offset = start - left
    snippet_start = max(0, match_offset - max_length // 2)
    snippet_end = min(len(snippet), snippet_start + max_length)
    if snippet_end - snippet_start < max_length:
        snippet_start = max(0, snippet_end - max_length)
    return snippet[snippet_start:snippet_end].strip()


def extract_job_metadata(text: str) -> tuple[str | None, str | None]:
    """Infer draft title and location from common job-posting headings."""
    title_match = JOB_TITLE_LABEL_PATTERN.search(text)
    title = title_match.group(1).strip() if title_match else None
    if not title:
        for line in text.splitlines():
            candidate = re.sub(r"^[\s#>*•-]+", "", line).strip().strip("*_`")
            if (
                candidate
                and len(candidate) <= 120
                and len(candidate.split()) <= 12
                and candidate.casefold().rstrip(":") not in NON_TITLE_HEADINGS
                and not candidate.casefold().startswith(("location:", "company:", "department:"))
                and not re.search(r"[.!?]", candidate)
                and not candidate.casefold().startswith(
                    ("we are looking", "we're looking", "we are seeking", "join our team", "the ideal candidate")
                )
            ):
                title = candidate.rstrip(":")
                break

    location_match = LOCATION_LABEL_PATTERN.search(text)
    location = location_match.group(1).strip() if location_match else None
    if location:
        location = location[:200]
    return title[:200] if title else None, location


SKILL_CREDIT = {"demonstrated": 100, "practical": 75, "listed": 50}
WORK_ACTION = re.compile(
    r"^(?:I\s+)?(?:built|developed|wrote|designed|implemented|automated|created|maintained|"
    r"deployed|integrated|debugged|optimized|analysed|analyzed|delivered|tested|managed|"
    r"configured|migrated|reconciled|published|led|used)\b", re.I
)


def evidence_level(quote: str) -> str:
    line = re.sub(r"^[^\w]+", "", quote.strip())
    if WORK_ACTION.search(line) and len(line.split()) >= 4:
        return "demonstrated"
    if re.search(r"\b(?:hands[- ]on|practical experience|worked with|used)\b", line, re.I):
        return "practical"
    return "listed"


def extract_skill_evidence(text: str, *, prioritize_work: bool = False) -> list[dict[str, Any]]:
    """Find known skill mentions and return short source snippets for review."""
    findings: list[dict[str, Any]] = []
    for canonical, aliases in SKILL_ALIASES.items():
        evidence: list[str] = []
        for alias in aliases:
            pattern = re.compile(rf"(?<!\w){re.escape(alias)}(?!\w)", re.IGNORECASE)
            for match in pattern.finditer(text):
                snippet = _evidence_snippet(text, match.start(), match.end())
                if canonical == "Product Management" and PRODUCT_FEATURE_PATTERN.search(snippet):
                    continue
                if snippet and snippet not in evidence:
                    evidence.append(snippet)
        if evidence:
            if prioritize_work:
                evidence.sort(key=lambda quote: SKILL_CREDIT[evidence_level(quote)], reverse=True)
            findings.append({"skill": canonical, "evidence": evidence[:3]})
    return findings


def _skill_section(text: str, skill: str) -> str | None:
    aliases = SKILL_ALIASES.get(skill, (skill,))
    sections: set[str] = set()
    active_section: str | None = None
    for line in text.splitlines():
        heading = re.sub(r"^[\s#>*•-]+", "", line)
        heading = re.sub(r"[*_`]+", "", heading).strip().rstrip(":").casefold()
        if any(cue in heading for cue in PREFERRED_SECTION_CUES):
            active_section = "preferred"
        elif any(cue in heading for cue in REQUIRED_SECTION_CUES):
            active_section = "required"
        elif heading in OTHER_SECTION_HEADINGS:
            active_section = None

        if any(
            re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", line, re.IGNORECASE)
            for alias in aliases
        ):
            if active_section:
                sections.add(active_section)

    if "required" in sections:
        return "required"
    if "preferred" in sections:
        return "preferred"
    return None


def _merge_case_insensitive(existing: Iterable[str], additions: Iterable[str]) -> list[str]:
    merged = list(existing)
    seen = {value.casefold() for value in merged}
    for value in additions:
        if value.casefold() not in seen:
            merged.append(value)
            seen.add(value.casefold())
    return merged


def analyze_job_description(description: str) -> dict[str, Any]:
    findings = extract_skill_evidence(description)
    title, location = extract_job_metadata(description)
    required: list[str] = []
    preferred: list[str] = []
    for finding in findings:
        context = " ".join(finding["evidence"]).casefold()
        section = _skill_section(description, finding["skill"])
        is_preferred = section == "preferred" if section else any(cue in context for cue in PREFERRED_CUES)
        destination = preferred if is_preferred else required
        destination.append(finding["skill"])

    experience_match = EXPERIENCE_PATTERN.search(description)
    if experience_match is None:
        experience_match = MINIMUM_EXPERIENCE_PATTERN.search(description)
    experience_years = float(experience_match.group(1)) if experience_match else None
    experience_evidence = (
        [_evidence_snippet(description, experience_match.start(), experience_match.end())]
        if experience_match
        else []
    )
    return {
        "title": title,
        "location": location,
        "required_skills": required,
        "preferred_skills": preferred,
        "skill_evidence": findings,
        "min_experience_years": experience_years,
        "experience_evidence": experience_evidence,
        "analyzer": "keyword_baseline",
    }


def candidate_contribution_text(resume_text: str) -> str:
    """Remove clauses that explicitly assign technical work to another team."""
    return re.sub(
        r"(?:^|(?<=[.!?;•]))[ \t]*(?:the|another|a separate)\s+"
        r"(?:[\w-]+\s+){0,3}team\s+"
        r"(?:operated|managed|ran|maintained|owned|deployed|used|built)\b"
        r"[^.!?;•]*?(?=[.!?;•]|\n\s*\n|,\s*(?:(?:while|and|but)\s+)?I\b|\Z)",
        "\n", resume_text, flags=re.IGNORECASE | re.MULTILINE,
    )


def internship_durations(text: str) -> list[dict[str, Any]]:
    """Keep explicit durations separate, including date rows split by PDF extraction."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    roles = [line for line in lines if re.search(r"\bintern\s*\|", line, re.I)
             and line.count("|") == 1]
    dated_roles = [line for line in lines if re.search(r"\b\d{4}\s*[-–—]\s*\w+\s+\d{4}\b", line)]
    durations = []
    for index, line in enumerate(lines):
        match = re.search(r"\b(\d{1,3})[ -]+months?\b", line, re.I)
        if not match or not int(match[1]):
            continue
        context = [line]
        inferred = False
        if not re.search(r"\bintern(?:ship)?\b", line, re.I):
            previous = lines[index - 1] if index else ""
            if not re.search(r"\bintern(?:ship)?\b", previous, re.I):
                if len(roles) != 1 or dated_roles != [line]:
                    continue
                previous = roles[0]
                inferred = True
            if not re.search(r"\b\d{4}\b|^\d+[ -]+months?\b", line, re.I):
                continue
            context.insert(0, previous)
        durations.append({"months": int(match[1]), "evidence": context, "needs_review": inferred})
    return durations


def analyze_candidate_resume(resume_text: str) -> dict[str, Any]:
    findings = extract_skill_evidence(candidate_contribution_text(resume_text), prioritize_work=True)
    experience_matches = list(EXPERIENCE_PATTERN.finditer(resume_text))
    experience_years = (
        max(float(match.group(1)) for match in experience_matches) if experience_matches else None
    )
    experience_evidence = [
        _evidence_snippet(resume_text, match.start(), match.end())
        for match in experience_matches[:3]
    ]
    summary = " ".join(experience_evidence)[:1000] or None
    return {
        "skills": [finding["skill"] for finding in findings],
        "skill_evidence": findings,
        "experience_years": experience_years,
        "experience_summary": summary,
        "internships": internship_durations(resume_text),
        "experience_evidence": experience_evidence,
        "analyzer": "keyword_baseline",
    }


def merge_skills(existing: list[str], additions: list[str]) -> list[str]:
    return _merge_case_insensitive(existing, additions)
