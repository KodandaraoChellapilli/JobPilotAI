"""Resume agent: truthful, job-specific tailoring. Facts are *selected and re-ordered*, never invented."""
from __future__ import annotations

import difflib
import re

from ..models import Job, ResumeVersion
from ..services.experience import total_years
from ..services.skills import extract_skills
from ..services.truth_guard import check_resume_facts, validate_generated
from .base import AgentContext, AgentError


def _relevance(bullet: str, job: Job) -> int:
    wanted = {s.lower() for s in job.required_skills + job.preferred_skills}
    hits = sum(1 for s in extract_skills(bullet) if s.lower() in wanted)
    title_words = {w for w in re.findall(r"[a-z]{4,}", job.title.lower())}
    return hits * 3 + len(title_words & set(re.findall(r"[a-z]{4,}", bullet.lower())))


def render_html(text: str) -> str:
    """Print-friendly HTML (also what the browser connector turns into the PDF it uploads)."""
    import html
    return ("<html><head><meta charset=utf-8><style>body{font:14px/1.5 Georgia,serif;max-width:760px;margin:2em auto}</style></head><body>"
            + html.escape(text).replace("\n", "<br>") + "</body></html>")


def render_text(c: dict) -> str:
    out = [f"# {c.get('name') or 'Your Name'}", " | ".join(x for x in (c.get("email"), c.get("phone")) if x), ""]
    if c.get("headline"):
        out += [c["headline"], ""]
    if c.get("summary"):
        out += ["## Summary", c["summary"], ""]
    if c.get("skills"):
        out += ["## Skills", ", ".join(c["skills"]), ""]
    if c.get("experience"):
        out.append("## Experience")
        for e in c["experience"]:
            out.append(f"**{e.get('title', '')}**" + (f" - {e['company']}" if e.get("company") else "") + f" ({e.get('start', '')} - {e.get('end', '')})")
            out += [f"- {b}" for b in e.get("bullets", [])]
            out.append("")
    for key, title in (("projects", "Projects"), ("education", "Education"), ("certifications", "Certifications")):
        if c.get(key):
            out += [f"## {title}"] + [f"- {x}" if isinstance(x, str) else f"- {x}" for x in c[key]] + [""]
    return "\n".join(out).strip() + "\n"


def quality_checks(content: dict, text: str) -> dict:
    """ATS-friendliness, grammar-ish and repetition checks (deterministic)."""
    issues, ats = [], []
    if not content.get("email"):
        ats.append("Add an email address - ATS and recruiters need contact details.")
    if not content.get("experience"):
        ats.append("No experience section.")
    if len(text.split()) > 900:
        ats.append("Resume is long (>900 words); aim for 1-2 pages.")
    if len(content.get("skills", [])) > 25:
        ats.append("Very long skills list; keep the most relevant ones.")
    bullets = [b for e in content.get("experience", []) for b in e.get("bullets", [])]
    seen: dict[str, int] = {}
    for b in bullets:
        k = re.sub(r"\W+", " ", b.lower()).strip()
        seen[k] = seen.get(k, 0) + 1
    issues += [f"Duplicate bullet: {k[:60]}" for k, n in seen.items() if n > 1]
    for m in re.finditer(r"\b(\w+)\s+\1\b", text, re.I):
        issues.append(f"Repeated word: '{m.group(0)}'")
    if re.search(r"[^\S\n]{3,}", text):
        issues.append("Irregular spacing found.")
    for b in bullets:
        if b and b[0].islower():
            issues.append(f"Bullet starts lowercase: {b[:40]}")
    return {"ats": ats, "issues": issues}


def tailor(ctx: AgentContext, job: Job | None = None, label: str = "") -> ResumeVersion:
    p = ctx.profile_dict()
    if not p["experience"] and not p["skills"]:
        raise AgentError("Add skills or experience to your profile before building a resume.")
    years = total_years(p["experience"])
    job_skills = (job.required_skills + job.preferred_skills) if job else []
    have = {s.lower(): s for s in p["skills"]}
    matched_req = [have[s.lower()] for s in (job.required_skills if job else []) if s.lower() in have]
    matched_pref = [have[s.lower()] for s in (job.preferred_skills if job else []) if s.lower() in have]
    skills = list(dict.fromkeys(matched_req + matched_pref + p["skills"]))[:25]

    experience = []
    for e in p["experience"]:
        bullets = sorted(e.get("bullets", []), key=lambda b: -_relevance(b, job)) if job else list(e.get("bullets", []))
        experience.append({**e, "bullets": bullets})

    facts = {"headline": p["headline"], "years": years, "skills": p["skills"], "matched_skills": matched_req + matched_pref,
             "job_title": job.title if job else "", "company": job.company if job else ""}
    summary = _safe_summary(ctx, p, facts, years)

    content = {"name": p["full_name"], "email": p["email"], "phone": p["phone"], "headline": p["headline"],
               "summary": summary, "skills": skills, "experience": experience, "education": p["education"],
               "certifications": p["certifications"], "projects": p["projects"]}
    problems = check_resume_facts(content, p)
    if problems:  # defence in depth: never persist a resume that contradicts the profile
        raise AgentError("Resume failed fact check: " + "; ".join(problems))
    text = render_text(content)
    covered = [s for s in job_skills if s.lower() in have]
    missing = [s for s in job_skills if s.lower() not in have]
    report = {
        **quality_checks(content, text),
        "keyword_coverage": round(100 * len(covered) / len(job_skills)) if job_skills else None,
        "missing_keywords": missing,
        "note": "Missing keywords are real gaps. They are reported, not added, because the resume may only contain facts from your profile.",
        "fact_check": "passed",
    }
    prior = ctx.db.query(ResumeVersion).filter_by(user_id=ctx.user.id, job_id=job.id if job else None).count()
    rv = ResumeVersion(user_id=ctx.user.id, job_id=job.id if job else None,
                       label=label or (f"{job.title} @ {job.company} (v{prior + 1})" if job else f"Base resume (v{prior + 1})"),
                       content=content, text=text, report=report, approved=False)
    ctx.db.add(rv)
    ctx.db.flush()
    ctx.audit("resume", "resume_tailored", resume_id=rv.id, job_id=job.id if job else None)
    return rv


def _safe_summary(ctx: AgentContext, profile: dict, facts: dict, years: float) -> str:
    from ..llm import HeuristicProvider
    res = ctx.generate("resume", "summary", facts)
    if res and not validate_generated(res.text, profile, years):
        return res.text.strip()
    if res:
        ctx.audit("resume", "llm_output_rejected", task="summary", problems=validate_generated(res.text, profile, years))
    return HeuristicProvider().generate("summary", facts).text


def diff_versions(a: ResumeVersion, b: ResumeVersion) -> str:
    return "\n".join(difflib.unified_diff(a.text.splitlines(), b.text.splitlines(), a.label, b.label, lineterm=""))
