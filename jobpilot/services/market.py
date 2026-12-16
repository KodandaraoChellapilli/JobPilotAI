"""Salary and company intelligence computed ONLY from postings the user has actually collected.
No external salary database is consulted and nothing is estimated from thin air; sample sizes are always shown."""
from __future__ import annotations

import re
from collections import Counter
from statistics import median, quantiles
from urllib.parse import quote_plus

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Application, Job
from .trust import trust_score

_NOISE = {"senior", "junior", "lead", "staff", "principal", "sr", "jr", "i", "ii", "iii", "remote", "the", "a", "of", "and"}


def _words(title: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", title.lower()) if w not in _NOISE}


def _mid(j: Job) -> float | None:
    lo, hi = j.salary_min, j.salary_max
    if lo and hi:
        return (lo + hi) / 2
    return float(lo or hi) if (lo or hi) else None


def _confidence(n: int) -> str:
    return "none" if n == 0 else "low" if n < 5 else "medium" if n < 15 else "good"


def salary_estimate(db: Session, user_id: int, title: str, location: str = "", expectation: int | None = None) -> dict:
    want = _words(title)
    jobs = db.scalars(select(Job).where(Job.user_id == user_id)).all()
    similar = [j for j in jobs if want and len(want & _words(j.title)) >= max(1, len(want) // 2)]
    if location:
        loc = location.lower()
        similar = [j for j in similar if loc in j.location.lower() or j.work_mode == "remote"]
    priced = [(j, m) for j in similar if (m := _mid(j)) and 10_000 <= m <= 2_000_000]
    values = sorted(m for _, m in priced)
    out = {"title": title, "location": location, "sample_size": len(values), "postings_matched": len(similar), "confidence": _confidence(len(values)),
           "low": None, "median": None, "high": None, "examples": [], "expectation": expectation, "advice": [],
           "basis": "Midpoints of salary ranges published in job postings you have collected. Not a market survey."}
    if not values:
        out["advice"].append("None of your saved postings for this title publish pay. Search more sources (Adzuna and Lever often include salary).")
        return out
    q = quantiles(values, n=4, method="inclusive") if len(values) > 1 else [values[0]] * 3
    out.update(low=round(q[0]), median=round(median(values)), high=round(q[2]),
               examples=[{"job_id": j.id, "title": j.title, "company": j.company, "midpoint": round(m), "source": j.source}
                         for j, m in sorted(priced, key=lambda t: -t[1])[:5]])
    if out["confidence"] == "low":
        out["advice"].append(f"Only {len(values)} posting(s) with pay: treat this as a hint, not a benchmark.")
    if expectation:
        if expectation > out["high"]:
            out["advice"].append(f"Your minimum (${expectation:,}) is above the 75th percentile of this sample (${out['high']:,}); be ready to justify it.")
        elif expectation < out["low"]:
            out["advice"].append(f"Your minimum (${expectation:,}) is below the 25th percentile (${out['low']:,}); you may be under-asking.")
        else:
            out["advice"].append(f"Your minimum (${expectation:,}) sits inside the middle half of this sample.")
    out["advice"].append("When asked for expectations, give a range anchored at or above the median and ask what band the role is budgeted at.")
    return out


def company_research(db: Session, user_id: int, name: str) -> dict:
    key = name.strip().lower()
    jobs = [j for j in db.scalars(select(Job).where(Job.user_id == user_id)) if j.company.strip().lower() == key]
    q = quote_plus(name.strip())
    links = [{"label": "Company website and news", "url": f"https://duckduckgo.com/?q={q}+company+news"},
             {"label": "LinkedIn company search", "url": f"https://www.linkedin.com/search/results/companies/?keywords={q}"},
             {"label": "Engineering blog", "url": f"https://duckduckgo.com/?q={q}+engineering+blog"},
             {"label": "Interview experiences", "url": f"https://duckduckgo.com/?q={q}+interview+experience"}]
    out = {"company": jobs[0].company if jobs else name.strip(), "open_roles": len(jobs), "links": links,
           "basis": "Aggregated from postings you have collected. Use the links to verify anything about the company itself."}
    if not jobs:
        out["note"] = "No saved postings from this company yet, so there is nothing verified to summarise."
        return out
    skills = Counter(s for j in jobs for s in j.required_skills + j.preferred_skills)
    pays = [m for j in jobs if (m := _mid(j))]
    trusts = [trust_score({"description": j.description, "company": j.company, "salary_min": j.salary_min, "posted_at": j.posted_at,
                           "required_skills": j.required_skills, "preferred_skills": j.preferred_skills})["score"] for j in jobs]
    apps = db.scalars(select(Application).where(Application.user_id == user_id, Application.job_id.in_([j.id for j in jobs]))).all()
    out.update(
        roles=[{"job_id": j.id, "title": j.title, "location": j.location, "work_mode": j.work_mode, "url": j.url, "source": j.source} for j in jobs[:25]],
        top_skills=[{"skill": s, "roles": n} for s, n in skills.most_common(8)],
        locations=sorted({j.location for j in jobs if j.location}), work_modes=dict(Counter(j.work_mode for j in jobs)),
        pay_midpoint_median=round(median(pays)) if pays else None, roles_with_pay=len(pays),
        average_posting_trust=round(sum(trusts) / len(trusts)),
        your_applications=[{"id": a.id, "job_id": a.job_id, "status": a.status} for a in apps])
    return out
