"""Derive reviewable criteria from the actual wording and order of a posting."""
import re
from functools import lru_cache

HEADINGS = {
    "required": ("required", "required skills", "requirements", "mandatory", "must have", "must have skills",
                 "must haves", "essential skills", "minimum qualifications", "required qualifications",
                 "what we are looking for", "what we're looking for"),
    "preferred": ("preferred", "preferred skills", "preferred qualifications", "good to have", "good to have skills",
                  "nice to have", "nice to haves", "bonus", "desirable", "optional skills"),
    "other": ("about the role", "about the job", "key responsibilities", "responsibilities",
              "what you will do", "what you'll do", "company overview", "what you will gain",
              "what we offer", "benefits", "how to apply", "perks", "about us"),
}
SECTIONS = {label: category for category, labels in HEADINGS.items() for label in labels}
DEGREES = {
    "BCA": r"b\.?\s*c\.?\s*a|bachelor(?:'s)? (?:of |in )?computer applications?",
    "MCA": r"m\.?\s*c\.?\s*a|master(?:'s)? (?:of |in )?computer applications?",
    "B.Tech": r"b\.?\s*tech|bachelor (?:of|in) technology",
    "M.Tech": r"m\.?\s*tech|master (?:of|in) technology",
    "B.Sc": r"b\.?\s*sc|bachelor of science",
    "M.Sc": r"m\.?\s*sc|master of science",
    "B.E.": r"b\.\s*e\.|bachelor of engineering",
    "MBA": r"m\.?\s*b\.?\s*a|master of business administration",
    "PhD": r"ph\.?\s*d|doctor of philosophy",
}
DEGREE_PATTERNS = {key: re.compile(rf"(?<!\w)(?:{expr})(?!\w)", re.I) for key, expr in DEGREES.items()}


def degrees(line: str) -> list[str]:
    return [key for key, pattern in DEGREE_PATTERNS.items() if pattern.search(line)]


def alternatives(label: str) -> list[str]:
    return list(dict.fromkeys(part.strip() for part in re.split(r"\s+or\s+", label.strip(), flags=re.I)
                              if part.strip()))


def requirement_lines(text: str, preferred_quotes=()):
    """Prefer labelled qualifications over incidental tool names in duties or benefits."""
    section = None
    lines = []
    for raw in text.splitlines():
        line = re.sub(r"^[\s#>*•\-]+", "", raw).strip().replace("**", "").replace("__", "")
        if not line:
            continue
        heading, _, tail = line.partition(":")
        label = " ".join(heading.casefold().replace("-", " ").split())
        if label in SECTIONS:
            section = SECTIONS[label]
            line = tail.strip()
        if line:
            lines.append((section, line))
    explicit = any(section in ("required", "preferred") for section, _ in lines)
    both = {section for section, _ in lines} >= {"required", "preferred"}
    for section, line in lines:
        if (explicit and section == "other") or (both and section is None):
            continue
        if section == "other" and not explicit:
            # A posting with only duties can still yield a draft.
            section = None
        for clause in re.split(r";\s*|(?<=[.!?])\s+(?=[A-Z])", line):
            preferred = re.search(r"\b(preferred|desirable|nice to have|good to have|a plus|bonus)\b", clause, re.I)
            mandatory = re.search(r"\b(required|mandatory|must have|essential)\b", clause, re.I)
            model_preferred = any(quote in clause.casefold() for quote in preferred_quotes)
            category = section or ("preferred" if not mandatory and (preferred or model_preferred) else "required")
            if clause.strip():
                yield category, clause.strip()


def education_requirements(text: str) -> list[dict]:
    result = []
    for category, line in requirement_lines(text):
        names = degrees(line)
        if names or re.search(r"\b(?:bachelor['’]?s?|master['’]?s?|university|college|related) degree\b", line, re.I):
            result.append({"category": category, "degrees": names, "quote": line})
    return result


@lru_cache(maxsize=4)
def _catalog_pattern(names: tuple[str, ...]):
    # Longest first avoids counting API again inside AI API and REST API.
    return re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, sorted(names, key=len, reverse=True))) + r")(?!\w)", re.I)


def is_make_tool(line: str) -> bool:
    return bool(re.search(r"\b(?:make\.com|n8n|zapier|power automate|with make\b|using make\b|"
                          r"make (?:workflows?|scenarios?|automations?)\b)|^(?:skills?:\s*)?make[.!]?$", line, re.I))


PROJECT = re.compile(r"\b(?:projects?\s+(?:in|using|on)\s+)?(ai|artificial intelligence|automation)"
                     r"(?:\s+(or|and)\s+(ai|automation))?(?:\s+projects?)?\b", re.I)


def _mentions(line, catalog, suggestions):
    special = []
    for match in PROJECT.finditer(line):
        if "project" not in match[0].lower():
            continue
        labels = ["Automation project" if word.casefold() == "automation" else "AI project"
                  for word in (match[1], match[3]) if word]
        if (match[2] or "").lower() == "and":
            special.extend((match.start(), match.end(), name) for name in labels)
        else:
            special.append((match.start(), match.end(), " or ".join(labels)))
    for match in re.finditer(r"\b(?:similar|equivalent) (?:automation )?(?:tools|platforms)\b", line, re.I):
        if re.search(r"\b(n8n|zapier|power automate|make\.com|workato)\b", line, re.I):
            special.append((match.start(), match.end(), "Similar automation tool"))
    for match in _catalog_pattern(tuple(catalog)).finditer(line):
        name = catalog[match[0].casefold()]
        if name == "Make" and match[0].casefold() == "make" and not is_make_tool(line):
            continue
        special.append((match.start(), match.end(), name))

    # Model suggestions may extend the vocabulary, never replace explicit source logic.
    for quote, label in suggestions:
        if quote not in line.casefold() or label.casefold() in catalog:
            continue
        match = re.search(r"(?<!\w)" + re.escape(label) + r"(?!\w)", line, re.I)
        if match and not any(a < match.end() and b > match.start() for a, b, _ in special):
            special.append((match.start(), match.end(), match[0]))
    return sorted(special, key=lambda item: item[0])


def _groups(line, mentions):
    """Separate AND conditions. A comma list ending in 'or' has one slot."""
    index = 0
    while index < len(mentions):
        start = index
        connectors = []
        while index + 1 < len(mentions):
            connector = line[mentions[index][1]:mentions[index+1][0]].strip().casefold()
            if not re.fullmatch(r",|/|,?\s*(?:or|and/or)(?: an?)?", connector):
                break
            if connector == "," and any(c != "," for c in connectors):
                break
            connectors.append(connector)
            index += 1
        labels = [m[2] for m in mentions[start:index+1]]
        if connectors and (connectors[-1] != "," or re.search(r"\b(?:one of|any of)\b", line, re.I)):
            yield " or ".join(dict.fromkeys(labels))
        else:
            yield from labels
        index += 1


def extract_requirements(text: str, aliases: dict, model_items=()) -> dict:
    catalog = {alias.casefold(): name for name, values in aliases.items() for alias in (name, *values)}
    suggestions = []
    preferred_quotes = set()
    for priority, item in model_items:
        label = item.skill.strip()
        quote = item.quote.strip().casefold()
        if priority == "preferred" and quote and label and label.casefold() in quote:
            preferred_quotes.add(quote)
        if (quote and 1 < len(label) <= 60 and len(label.split()) <= 5 and label.casefold() in quote
                and not re.search(r",|;|\n|\b(?:and|or|degree|projects?|portfolio|tools?|skills?)\b", label, re.I)):
            suggestions.append((quote, label))
    findings = {}
    for category, line in requirement_lines(text, preferred_quotes):
        academic = degrees(line) or re.search(r"\b(?:related|university|college) degree\b", line, re.I)
        mentions = _mentions(line, catalog, [] if academic else suggestions)
        for name in _groups(line, mentions):
            key = tuple(sorted(s.casefold() for s in alternatives(name)))
            if key not in findings or (category == "required" and findings[key]["category"] == "preferred"):
                findings[key] = {"skill": name, "category": category, "evidence": []}
            row = findings[key]
            if line not in row["evidence"] and len(row["evidence"]) < 3:
                row["evidence"].append(line)
    return {
        "required_skills": [r["skill"] for r in findings.values() if r["category"] == "required"],
        "preferred_skills": [r["skill"] for r in findings.values() if r["category"] == "preferred"],
        "skill_evidence": [{"skill": r["skill"], "evidence": r["evidence"]} for r in findings.values()],
        "education_requirements": education_requirements(text),
    }
