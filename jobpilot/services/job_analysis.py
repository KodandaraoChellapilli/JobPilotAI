"""Job description analysis: required/preferred skills, experience, work mode, salary."""
from __future__ import annotations

import re

from .skills import extract_skills

_PREFERRED = re.compile(r"nice[ -]to[ -]have|preferred|bonus|a plus|is a plus|good to have|desirable|ideally", re.I)
_REQUIRED = re.compile(r"requirements?|qualifications?|must[ -]have|what you(?:'|’)ll need|you have|responsibilit|what you(?:'|’)ll do|about you|required", re.I)
_YEARS = re.compile(r"(\d{1,2})\s*\+?\s*(?:-\s*\d{1,2}\s*)?(?:years?|yrs?)", re.I)
_SALARY = re.compile(r"\$\s?(\d{2,3}(?:,\d{3})?)\s*(k)?\s*(?:-|–|to)\s*\$?\s?(\d{2,3}(?:,\d{3})?)\s*(k)?", re.I)


def analyze_description(text: str) -> dict:
    required: list[str] = []
    preferred: list[str] = []
    state = "required"
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        is_heading = len(line) < 80 and (line.endswith(":") or line.isupper() or line.startswith("#"))
        if _PREFERRED.search(line) and (is_heading or len(line) < 80):
            state = "preferred"
        elif is_heading and _REQUIRED.search(line):
            state = "required"
        inline_pref = bool(_PREFERRED.search(line)) and not is_heading
        for s in extract_skills(line):
            (preferred if (state == "preferred" or inline_pref) else required).append(s)
    req = list(dict.fromkeys(required))
    pref = [s for s in dict.fromkeys(preferred) if s not in req]
    years = [int(m.group(1)) for m in _YEARS.finditer(text or "") if int(m.group(1)) <= 20]
    return {
        "required_skills": req,
        "preferred_skills": pref,
        "min_years": max(years) if years else None,
        "work_mode": detect_work_mode(text or ""),
        "salary": parse_salary(text or ""),
        "flags": detect_flags(text or ""),
    }


def detect_work_mode(text: str) -> str:
    t = text.lower()
    if "hybrid" in t:
        return "hybrid"
    if re.search(r"\bremote\b|work from home|fully distributed", t):
        return "remote"
    if re.search(r"on-?site|in[- ]office", t):
        return "onsite"
    return "unknown"


def parse_salary(text: str) -> tuple[int, int] | None:
    m = _SALARY.search(text)
    if not m:
        return None

    def num(v: str, k: str | None) -> int:
        n = int(v.replace(",", ""))
        return n * 1000 if (k or n < 1000) else n

    lo, hi = num(m.group(1), m.group(2) or m.group(4)), num(m.group(3), m.group(4))
    if lo > hi or lo < 10_000:  # implausible -> treat as unreliable rather than guess
        return None
    return lo, hi


def detect_flags(text: str) -> list[str]:
    t = text.lower()
    flags = []
    if re.search(r"security clearance|ts/sci|secret clearance", t):
        flags.append("Requires a security clearance")
    if re.search(r"no sponsorship|unable to sponsor|not able to sponsor|without sponsorship|must be authorized to work", t):
        flags.append("Employer will not sponsor work visas / requires existing work authorization")
    if re.search(r"u\.?s\.? citizen", t):
        flags.append("Mentions U.S. citizenship requirement")
    return flags
