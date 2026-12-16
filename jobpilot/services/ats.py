"""ATS compatibility scoring and keyword analysis. Deterministic and explainable: every point lost has a reason
and a fix. Keyword suggestions are reported as gaps - the tool never adds a skill you haven't got."""
from __future__ import annotations

import re
from collections import Counter

from .skills import extract_skills

ACTION_VERBS = set("""built designed developed led managed created implemented delivered improved reduced increased launched automated
optimized optimised migrated architected analysed analyzed deployed owned drove established streamlined mentored coordinated resolved
wrote engineered integrated maintained scaled shipped trained presented negotiated planned secured tested refactored modernized""".split())
STOP = set("""the a an and or of to in for on with as at by from is are be this that will you your we our their they it its not but
can have has had who which what when where than then also etc per into more most such other any all new strong experience work
working team teams role job company ability skills years year including include required preferred responsibilities requirements
about us join looking candidate must should may help using use used across within are were been being able need needs""".split())
HEADINGS = {"summary": r"summary|profile|objective|about", "skills": r"skills|technologies|core competencies",
            "experience": r"experience|employment|work history", "education": r"education"}


def _grade(n: float) -> str:
    return "Excellent" if n >= 85 else "Good" if n >= 70 else "Needs work" if n >= 50 else "Poor"


def _bullets(content: dict) -> list[str]:
    return [b for e in content.get("experience", []) for b in e.get("bullets", []) if b]


def keyword_analysis(content: dict, text: str, job: dict | None) -> dict:
    have = {s.lower() for s in content.get("skills", [])} | {s.lower() for s in extract_skills(text)}
    out: dict = {"matched": [], "missing_required": [], "missing_preferred": [], "other_terms": [], "coverage": None}
    if not job:
        return out
    req, pref = job.get("required_skills", []), job.get("preferred_skills", [])
    out["matched"] = [s for s in req + pref if s.lower() in have]
    out["missing_required"] = [s for s in req if s.lower() not in have]
    out["missing_preferred"] = [s for s in pref if s.lower() not in have]
    total = len(req) + len(pref)
    out["coverage"] = round(100 * len(out["matched"]) / total) if total else None
    low = text.lower()
    terms = Counter(w for w in re.findall(r"[a-z][a-z+#.\-]{3,}", (job.get("description") or "").lower()) if w not in STOP)
    known = {s.lower() for s in req + pref}
    out["other_terms"] = [w for w, n in terms.most_common(40) if n >= 2 and w not in low and w not in known][:10]
    return out


def ats_score(content: dict, text: str, job: dict | None = None) -> dict:
    """Score 0-100. With a job, keyword coverage is scored (30 pts); without, those points are re-spread."""
    parts: list[dict] = []
    words = len(text.split())
    bullets = _bullets(content)

    def add(name, got, mx, tips):
        parts.append({"name": name, "score": round(got, 1), "max": mx, "tips": [t for t in tips if t]})

    # contact (10)
    c = [bool(content.get("name")), bool(content.get("email")), bool(content.get("phone"))]
    add("Contact details", 10 * sum(c) / 3, 10, [None if c[0] else "Add your full name.", None if c[1] else "Add an email address.", None if c[2] else "Add a phone number."])
    # sections (15)
    has = {"summary": bool(content.get("summary")), "skills": bool(content.get("skills")), "experience": bool(content.get("experience")), "education": bool(content.get("education"))}
    add("Standard sections", 15 * sum(has.values()) / 4, 15, [f"Add a {k.title()} section (ATS parsers look for it)." for k, v in has.items() if not v])
    # impact: numbers (15) and action verbs (10)
    if bullets:
        quant = sum(1 for b in bullets if re.search(r"\d", b)) / len(bullets)
        verbs = sum(1 for b in bullets if b.split()[0].lower().strip(",.") in ACTION_VERBS) / len(bullets)
    else:
        quant = verbs = 0
    add("Quantified impact", 15 * min(quant / 0.5, 1), 15, [] if quant >= 0.5 else ["Add real numbers (%, $, volume, time saved) to at least half your bullets - only where true."])
    add("Strong action verbs", 10 * min(verbs / 0.6, 1), 10, [] if verbs >= 0.6 else ["Start bullets with action verbs such as Built, Led, Reduced, Automated."])
    # length (10)
    ln = 10 if 300 <= words <= 800 else 6 if 200 <= words < 300 or 800 < words <= 1000 else 2
    add("Length", ln, 10, [] if ln == 10 else [f"{words} words: aim for 300-800 (1-2 pages)."])
    # formatting (10)
    odd = len(re.findall(r"[^\x00-\x7F\u2013\u2014\u2022\u2019\u201c\u201d]", text))
    fmt = 10 - (3 if odd > 5 else 0) - (3 if re.search(r"[^\S\n]{3,}", text) else 0) - (2 if "|" in text.replace(" | ", "") else 0)
    add("Clean formatting", max(fmt, 0), 10, [None if odd <= 5 else "Remove decorative symbols/emoji.", None if fmt >= 8 else "Use single-column plain text; avoid tables and tab spacing."])
    # keywords (30 with a job)
    kw = keyword_analysis(content, text, job)
    if job and kw["coverage"] is not None:
        tips = ([f"Missing required keyword: {s} (add only if you genuinely have it)." for s in kw["missing_required"][:5]])
        add("Keyword match", 30 * kw["coverage"] / 100, 30, tips)
    total_max = sum(p["max"] for p in parts)
    score = round(100 * sum(p["score"] for p in parts) / total_max)
    suggestions = [t for p in sorted(parts, key=lambda p: p["score"] - p["max"]) for t in p["tips"]][:8]
    return {"score": score, "grade": _grade(score), "breakdown": parts, "keywords": kw, "suggestions": suggestions,
            "word_count": words, "job_specific": bool(job)}
