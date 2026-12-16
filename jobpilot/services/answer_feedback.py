"""Mock-interview answer grader (deterministic, explainable, no model needed)."""
from __future__ import annotations

import re

from .skills import extract_skills
from .truth_guard import unsupported_skills

_STAR = {
    "situation": r"\b(when|while|at my|in my|our team|the project|we were|there was|last year|faced|context)\b",
    "task": r"\b(responsible|my role|my goal|needed to|had to|tasked|objective|the challenge|asked to)\b",
    "action": r"\b(i (?:built|led|designed|wrote|implemented|created|decided|analy[sz]ed|proposed|set up|fixed|automated|organi[sz]ed|migrated|reduced|introduced|added|ran|used|developed|rebuilt|rewrote|refactored|replaced|removed|deployed|configured|tested|documented|investigated|worked|coordinated|negotiated|prioriti[sz]ed|mentored|reviewed|updated|improved|cleaned|monitored)|i then|so i|i started)\b",
    "result": r"\b(result(?:ed)?|outcome|as a result|led to|improved|reduced|increased|saved|delivered|achieved|which meant|ended up)\b",
}
_FILLER = re.compile(r"\b(um+|uh+|like,|you know|basically|kind of|sort of|i guess|stuff like that)\b", re.I)
_NUMBERS = re.compile(r"\b\d+(?:[.,]\d+)?\s?(?:%|percent|x|k|m|ms|seconds?|minutes?|hours?|days?|weeks?|months?|users?|customers?|records?|rows?|tb|gb|\$)?")


def grade_answer(question: str, answer: str, profile: dict, job_skills: list[str]) -> dict:
    text = (answer or "").strip()
    words = text.split()
    n = len(words)
    low = text.lower()
    star = {k: bool(re.search(p, low)) for k, p in _STAR.items()}
    behavioral = "star" in question.lower() or any(w in question.lower() for w in ("tell me about a time", "describe a time", "describe a deadline", "disagree"))
    numbers = len(_NUMBERS.findall(text))
    i_count, we_count = len(re.findall(r"\bi\b", low)), len(re.findall(r"\bwe\b", low))
    mentioned = [s for s in job_skills if s in extract_skills(text)]
    invented = unsupported_skills(text, profile)

    strengths, improve = [], []
    pts = 0.0
    # structure (35)
    if behavioral:
        got = sum(star.values())
        pts += 35 * got / 4
        (strengths if got >= 3 else improve).append(f"STAR coverage {got}/4" + ("" if got >= 3 else f" - missing: {', '.join(k for k, v in star.items() if not v)}"))
    else:
        pts += 35 if n >= 40 else 35 * n / 40
    # specificity (25)
    pts += min(25, numbers * 10)
    (strengths if numbers else improve).append("Includes concrete numbers/metrics" if numbers else "Add a measurable result (%, time saved, volume) - only if it is true")
    # length (15)
    if 60 <= n <= 220:
        pts += 15; strengths.append(f"Good length ({n} words)")
    elif n < 60:
        pts += 15 * n / 60; improve.append(f"Too short ({n} words) - aim for 60-220")
    else:
        pts += 8; improve.append(f"Long ({n} words) - tighten to the key story")
    # ownership (10)
    if i_count and (not we_count or i_count >= we_count):
        pts += 10; strengths.append("Clear personal ownership ('I' language)")
    else:
        pts += 3; improve.append("Say what *you* did, not just what 'we' did")
    # relevance (10)
    if job_skills:
        pts += 10 * min(1, len(mentioned) / max(1, min(3, len(job_skills))))
        (strengths if mentioned else improve).append(f"Touches job skills: {', '.join(mentioned)}" if mentioned else "Connect your answer to the skills this job asks for")
    else:
        pts += 10
    # polish (5)
    fillers = len(_FILLER.findall(text))
    pts += 5 if fillers <= 1 else 1
    if fillers > 1:
        improve.append(f"Cut filler words ({fillers} found)")
    warnings = []
    if invented:
        pts = max(0, pts - 15)
        warnings.append("You mention skills that are not in your profile: " + ", ".join(invented) + ". Only claim what you can back up in the interview.")
    if n == 0:
        return {"score": 0, "verdict": "Write an answer first.", "strengths": [], "improvements": ["Answer is empty"], "star": star, "warnings": [], "words": 0}
    score = round(min(100, pts))
    return {"score": score, "verdict": "Strong" if score >= 80 else "Solid, can improve" if score >= 60 else "Needs work",
            "strengths": strengths, "improvements": improve, "star": star, "warnings": warnings, "words": n}
