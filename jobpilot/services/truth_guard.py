"""Guards that keep AI output grounded in the candidate's real profile (README: never invent facts)."""
from __future__ import annotations

import re

from .skills import extract_skills

_YEAR_CLAIM = re.compile(r"(\d{1,2})\+?\s*years?", re.I)


def unsupported_skills(text: str, profile: dict) -> list[str]:
    """Skills named in `text` that the candidate's profile does not list."""
    have = {s.lower() for s in profile.get("skills", [])}
    have |= {s.lower() for s in extract_skills(" ".join(
        [profile.get("summary", ""), profile.get("headline", "")]
        + [" ".join([e.get("title", "")] + list(e.get("bullets", []))) for e in profile.get("experience", [])]
        + [" ".join(p.get("bullets", [])) if isinstance(p, dict) else str(p) for p in profile.get("projects", [])]
    ))}
    return [s for s in extract_skills(text) if s.lower() not in have]


def unsupported_year_claims(text: str, actual_years: float) -> list[str]:
    return [m.group(0) for m in _YEAR_CLAIM.finditer(text) if int(m.group(1)) > actual_years + 0.5]


def validate_generated(text: str, profile: dict, actual_years: float, employer_skills: list[str] | None = None) -> list[str]:
    """Return a list of problems; empty means the text passed. Employer-side skills are allowed only
    when phrased as interest, which we approximate by exempting them if the profile also has them."""
    problems = []
    bad = unsupported_skills(text, profile)
    if bad:
        problems.append("Mentions skills not in your profile: " + ", ".join(bad))
    yrs = unsupported_year_claims(text, actual_years)
    if yrs:
        problems.append("Claims more experience than your profile supports: " + ", ".join(yrs))
    return problems


def check_resume_facts(resume: dict, profile: dict) -> list[str]:
    """Every employer/title/date/education/cert in a tailored resume must exist in the source profile."""
    problems = []
    src_exp = {(e.get("company"), e.get("title"), e.get("start"), e.get("end")) for e in profile.get("experience", [])}
    for e in resume.get("experience", []):
        if (e.get("company"), e.get("title"), e.get("start"), e.get("end")) not in src_exp:
            problems.append(f"Experience entry not in profile: {e.get('title')} @ {e.get('company')}")
    have_skills = {s.lower() for s in profile.get("skills", [])}
    for s in resume.get("skills", []):
        if s.lower() not in have_skills:
            problems.append(f"Skill not in profile: {s}")
    for key in ("education", "certifications"):
        src = [str(x) for x in profile.get(key, [])]
        for x in resume.get(key, []):
            if str(x) not in src:
                problems.append(f"{key[:-1].title()} not in profile: {x}")
    src_bullets = {b for e in profile.get("experience", []) for b in e.get("bullets", [])}
    for e in resume.get("experience", []):
        for b in e.get("bullets", []):
            if b not in src_bullets:
                problems.append(f"Bullet not from profile: {b[:60]}")
    return problems
