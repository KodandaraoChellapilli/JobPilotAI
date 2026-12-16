"""Profile agent: resume text -> structured candidate profile (the shared, user-approved source of truth)."""
from __future__ import annotations

import re

from ..services.skills import extract_skills

_SECTIONS = {
    "summary": r"summary|profile|objective|about",
    "skills": r"skills?|technologies|technical skills|core competencies",
    "experience": r"(?:work |professional )?experience|employment|work history",
    "education": r"education|academics",
    "certifications": r"certifications?|licenses?",
    "projects": r"projects?",
}
_DATES = re.compile(r"((?:\d{4}(?:[-/]\d{1,2})?)|(?:[A-Za-z]{3,9}\.? \d{4}))\s*(?:-|–|—|to)\s*((?:\d{4}(?:[-/]\d{1,2})?)|(?:[A-Za-z]{3,9}\.? \d{4})|present|current)", re.I)
_MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}


def _norm_date(s: str) -> str:
    s = s.strip().lower().rstrip(".")
    if s in ("present", "current"):
        return "Present"
    m = re.match(r"([a-z]{3})[a-z]*\.? (\d{4})", s)
    if m and m.group(1) in _MONTHS:
        return f"{m.group(2)}-{_MONTHS[m.group(1)]:02d}"
    return s


def _heading(line: str) -> str | None:
    t = line.strip().strip("#:*_ ").lower()
    if not t or len(t) > 40:
        return None
    for key, pat in _SECTIONS.items():
        if re.fullmatch(pat, t):
            return key
    return None


def parse_resume_text(text: str) -> dict:
    """Best-effort parser. Output is a *draft* the user must review and edit before it's relied on."""
    text = text[:200_000]                      # a resume is never this long; bounds worst-case parse time
    lines = [l.rstrip() for l in text.replace("\r", "").split("\n")]
    out: dict = {"full_name": "", "email": "", "phone": "", "headline": "", "summary": "", "skills": [],
                 "experience": [], "education": [], "certifications": [], "projects": [], "warnings": []}
    first = next((l.strip() for l in lines if l.strip()), "")
    if first and not _heading(first) and "@" not in first and len(first.split()) <= 5:
        out["full_name"] = first.strip("# ")
    m = re.search(r"[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63})+", text) if "@" in text else None   # bounded: no quadratic backtracking
    out["email"] = m.group(0) if m else ""
    m = re.search(r"\+?\d[\d\s().-]{8,}\d", text)
    out["phone"] = m.group(0).strip() if m else ""

    sections: dict[str, list[str]] = {}
    cur = "header"
    for l in lines:
        h = _heading(l)
        if h:
            cur = h
            sections.setdefault(cur, [])
        else:
            sections.setdefault(cur, []).append(l)

    out["summary"] = " ".join(x.strip() for x in sections.get("summary", []) if x.strip())
    skill_text = " ".join(sections.get("skills", []))
    listed = [s.strip(" -•*") for s in re.split(r"[,;|\n•]", skill_text) if s.strip(" -•*")]
    known = extract_skills(skill_text)
    out["skills"] = list(dict.fromkeys(known + [s for s in listed if len(s) <= 30 and s.lower() not in {k.lower() for k in known}]))

    cur_e: dict | None = None
    for l in sections.get("experience", []):
        s = l.strip()
        if not s:
            continue
        if s[0] in "-*•":
            if cur_e is not None:
                cur_e["bullets"].append(s.lstrip("-*• ").strip())
            continue
        dm = _DATES.search(s)
        if dm:
            head = re.sub(r"[\(\[]?\s*$", "", s[:dm.start()]).strip(" ,|-–—()[]")
            if not head:  # dates on their own line: attach to previous entry
                if cur_e is not None:
                    cur_e["start"], cur_e["end"] = _norm_date(dm.group(1)), _norm_date(dm.group(2))
                continue
            parts = [p.strip() for p in re.split(r"\s+at\s+|\s+[-–—|@]\s+|\s*\|\s*|,\s+(?=[A-Z])", head, maxsplit=1)]
            cur_e = {"title": parts[0], "company": parts[1] if len(parts) > 1 else "",
                     "start": _norm_date(dm.group(1)), "end": _norm_date(dm.group(2)), "bullets": []}
            out["experience"].append(cur_e)
        elif cur_e is None or cur_e["bullets"]:
            parts = [p.strip() for p in re.split(r"\s+at\s+|\s+[-–—|@]\s+|\s*\|\s*|,\s+(?=[A-Z])", s, maxsplit=1)]
            cur_e = {"title": parts[0], "company": parts[1] if len(parts) > 1 else "", "start": "", "end": "", "bullets": []}
            out["experience"].append(cur_e)
        elif cur_e is not None and not cur_e["company"]:
            cur_e["company"] = s
    for key in ("education", "certifications", "projects"):
        out[key] = [x.strip(" -•*") for x in sections.get(key, []) if x.strip(" -•*")]

    if not out["skills"]:
        out["skills"] = extract_skills(text)
        out["warnings"].append("No Skills section found; skills were inferred from the whole resume. Please review.")
    for e in out["experience"]:
        if not e["start"]:
            out["warnings"].append(f"Missing dates for '{e['title']}' - add them so experience can be calculated.")
    if not out["experience"]:
        out["warnings"].append("No work experience detected. Use a heading like 'Experience' and 'Title - Company, 2020-2023' lines.")
    return out
