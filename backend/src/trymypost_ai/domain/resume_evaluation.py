"""Deterministic, source-grounded resume rubric. No provider or persistence."""

from __future__ import annotations

from dataclasses import dataclass
import re

RUBRIC_VERSION = "1.0.0"
WEIGHTS = (25, 20, 20, 15, 10, 10)
SECTION_WORDS = {
    "summary": r"(?:professional[ \t]+)?summary|profile|resumo|perfil",
    "experience": r"(?:work[ \t]+)?experience|employment|experi[eê]ncia(?:[ \t]+profissional)?|hist[oó]rico[ \t]+profissional",
    "education": r"education|academic[ \t]+background|formation|forma[çc][aã]o(?:[ \t]+acad[eê]mica)?|educa[çc][aã]o",
    "skills": r"(?:technical[ \t]+)?skills|compet[eê]ncias|habilidades|technologies",
}
ACTION = re.compile(r"\b(built|developed|led|created|improved|delivered|desenvolv|criou|lider|implement|constru|entreg|automat|projet)\w*\b", re.I)
DATE = re.compile(r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|fev|abr|mai|ago|set|out|nov|dez)[a-zç]*[/. -]*\d{4}|\b(?:19|20)\d{2}\b", re.I)


@dataclass(frozen=True)
class Evidence:
    start: int
    end: int
    text: str


@dataclass(frozen=True)
class Criterion:
    id: str
    earned: int
    possible: int
    status: str
    evidence: tuple[Evidence, ...]


@dataclass(frozen=True)
class Finding:
    priority: int
    criterion: str
    problem: str
    action: str
    evidence: tuple[Evidence, ...]


@dataclass(frozen=True)
class ResumeAssessment:
    rubric_version: str
    score: int | None
    criteria: tuple[Criterion, ...]
    warnings: tuple[str, ...]
    findings: tuple[Finding, ...]


@dataclass(frozen=True)
class Requirement:
    text: str
    kind: str
    status: str
    job_evidence: Evidence
    resume_evidence: Evidence | None


@dataclass(frozen=True)
class JobCoverage:
    score: int | None
    requirements: tuple[Requirement, ...]
    warnings: tuple[str, ...]


def _evidence(text: str, match: re.Match[str]) -> Evidence:
    return Evidence(match.start(), match.end(), text[match.start():match.end()])


def _first(text: str, pattern: str | re.Pattern[str]) -> Evidence | None:
    match = re.search(pattern, text, re.I | re.M) if isinstance(pattern, str) else pattern.search(text)
    return _evidence(text, match) if match else None


def is_readable_resume_text(text: str) -> bool:
    words = re.findall(r"\w+", text, re.UNICODE)
    return len(text.strip()) >= 30 and len(words) >= 5 and text.count("�") < max(2, len(text) // 20)


def evaluate_resume(text: str) -> ResumeAssessment:
    ids = ("recoverable_text", "structure", "experience", "clarity", "contextualized_skills", "consistency")
    if not is_readable_resume_text(text):
        return ResumeAssessment(
            RUBRIC_VERSION, None,
            tuple(Criterion(key, 0, weight, "unavailable", ()) for key, weight in zip(ids, WEIGHTS)),
            ("resume_text_unreadable",), (),
        )

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    sections = {
        key: _first(text, rf"^[ \t]*(?:#{{1,6}}[ \t]*)?(?:{pattern})[ \t]*(?:[:：]|$)")
        for key, pattern in SECTION_WORDS.items()
    }
    email = _first(text, r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
    section_evidence = tuple(value for value in sections.values() if value)
    structure = 5 * (bool(email) + bool(sections["experience"]) + bool(sections["education"]) + bool(sections["skills"]))

    experience_section = sections["experience"]
    experience_text = text[experience_section.end:] if experience_section else ""
    next_sections = [value.start for key, value in sections.items() if key != "experience" and value and experience_section and value.start > experience_section.end]
    if next_sections:
        experience_text = text[experience_section.end:min(next_sections)] if experience_section else ""
    action = ACTION.search(experience_text)
    action_evidence = None
    if action and experience_section:
        offset = experience_section.end + action.start()
        line_start = text.rfind("\n", experience_section.end, offset) + 1
        line_end = text.find("\n", offset)
        if line_end < 0:
            line_end = len(text)
        action_evidence = Evidence(line_start, line_end, text[line_start:line_end])
    date = _first(experience_text, DATE)
    if date and experience_section:
        date = Evidence(experience_section.end + date.start, experience_section.end + date.end, date.text)
    experience_points = (5 if experience_section else 0) + (5 if date else 0) + (10 if action else 0)

    long_lines = [line for line in lines if len(line) > 180]
    seen_lines: set[str] = set()
    repeated_lines: list[str] = []
    for line in lines:
        folded = line.casefold()
        if folded in seen_lines:
            repeated_lines.append(line)
        seen_lines.add(folded)
    repeated = len(repeated_lines)
    clarity = max(0, 15 - min(9, len(long_lines) * 3) - min(6, repeated * 3))
    clarity_evidence = tuple(filter(None, (_first(text, re.escape(line)) for line in long_lines[:2] + repeated_lines[:2])))

    skill_section = sections["skills"]
    skill_text = text[skill_section.end:skill_section.end + 10_000] if skill_section else ""
    skill_tokens = {token.casefold() for token in re.findall(r"[\w#+.]{2,}", skill_text) if token.casefold() not in {"skills", "and", "the", "com", "para"}}
    demonstrated = any(re.search(rf"\b{re.escape(token)}\b", experience_text, re.I) for token in skill_tokens) and bool(action)
    skills = 10 if demonstrated else (3 if skill_section else 0)

    # Only an explicit reversed year range is penalized; ongoing words are locale-neutral.
    reversed_range = re.search(r"\b((?:19|20)\d{2})\s*[-–—]\s*((?:19|20)\d{2})\b", experience_text)
    reversed_range_evidence = None
    if reversed_range and int(reversed_range.group(1)) > int(reversed_range.group(2)) and experience_section:
        start = experience_section.end + reversed_range.start()
        end = experience_section.end + reversed_range.end()
        reversed_range_evidence = Evidence(start, end, text[start:end])
    consistency = 5 if reversed_range_evidence else 10
    date_evidence = tuple(value for value in (reversed_range_evidence, date, email) if value)
    values = (25, structure, experience_points, clarity, skills, consistency)
    evidences = (
        tuple(filter(None, (_first(text, r"\S.{0,60}"),))),
        section_evidence + ((email,) if email else ()),
        tuple(value for value in (experience_section, date, action_evidence) if value),
        clarity_evidence,
        tuple(value for value in (skill_section, action_evidence) if value),
        date_evidence,
    )
    criteria = tuple(
        Criterion(key, earned, weight, "ok" if earned == weight else "attention", evidence)
        for key, earned, weight, evidence in zip(ids, values, WEIGHTS, evidences)
    )
    messages = {
        "structure": ("Add identifiable sections and contact information.", "Add clear section headings and a readable contact method."),
        "experience": ("Show dates and concrete work in the experience section.", "Describe roles, periods, and work you actually performed."),
        "clarity": ("Shorten long or repeated lines.", "Keep each statement specific and concise."),
        "contextualized_skills": ("Connect listed skills to actual work.", "Describe where you used each relevant skill."),
        "consistency": ("Check the order of dates in the experience section.", "Correct the period using the dates in your records."),
    }
    findings = tuple(
        Finding(weight - earned, key, messages[key][0], messages[key][1], evidence)
        for key, earned, weight, evidence in zip(ids, values, WEIGHTS, evidences)
        if earned < weight and key in messages
    )
    return ResumeAssessment(RUBRIC_VERSION, sum(values), criteria, (), tuple(sorted(findings, key=lambda item: -item.priority)))


def evaluate_job_coverage(resume_text: str, job_description: str) -> JobCoverage:
    requirements: list[Requirement] = []
    for sentence in re.finditer(r"[^.\n]+", job_description):
        line = sentence.group()
        position = sentence.start()
        stripped = line.strip()
        if not stripped:
            continue
        if re.search(r"\b(may|might|perhaps|possibly|talvez|pode)\b", stripped, re.I):
            start = position + line.find(stripped)
            evidence = Evidence(start, start + len(stripped), job_description[start:start + len(stripped)])
            requirements.append(Requirement(stripped, "unclear", "ambiguous", evidence, None))
            continue
        mandatory = re.search(r"\b(required|must|mandatory|obrigat[oó]ri[oa]|requisito)\b", stripped, re.I)
        desirable = re.search(r"\b(nice to have|preferred|desirable|desej[aá]vel|diferencial)\b", stripped, re.I)
        if not mandatory and not desirable:
            continue
        content = re.sub(r"^[^:]{1,40}:\s*", "", stripped).strip(" .")
        for part in re.split(r"\s+(?:and|e)\s+|[,;]", content, flags=re.I):
            requirement_text = part.strip(" .")
            if not requirement_text:
                continue
            start = position + line.find(requirement_text)
            job_ev = Evidence(start, start + len(requirement_text), job_description[start:start + len(requirement_text)])
            resume_ev = _first(resume_text, re.escape(requirement_text))
            requirements.append(Requirement(requirement_text, "mandatory" if mandatory else "desirable", "matched" if resume_ev else "missing_evidence", job_ev, resume_ev))
    denominator = sum(2 if item.kind == "mandatory" else 1 for item in requirements if item.kind != "unclear")
    numerator = sum((2 if item.kind == "mandatory" else 1) for item in requirements if item.status == "matched")
    return JobCoverage(round(100 * numerator / denominator) if denominator else None, tuple(requirements), () if denominator else ("job_requirements_unclear",))
