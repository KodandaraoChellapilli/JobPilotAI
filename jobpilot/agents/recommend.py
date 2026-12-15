"""Recommendation agent: rank the user's stored jobs by fit AND practicality, and say why.
Every reason is computed from real data (match detail, salary, trust, recency) - nothing is invented."""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import select

from ..models import Application, Job, Match
from ..services.trust import trust_score
from . import analysis
from .base import AgentContext


def _age_days(posted: str) -> int | None:
    try:
        return (date.today() - datetime.fromisoformat(posted[:10]).date()).days
    except ValueError:
        return None


def recommend(ctx: AgentContext, limit: int = 10, min_score: float = 0) -> dict:
    p = ctx.profile_dict()
    applied = set(ctx.db.scalars(select(Application.job_id).where(Application.user_id == ctx.user.id, Application.status != "cancelled")))
    latest = {m.job_id: m for m in ctx.db.scalars(select(Match).where(Match.user_id == ctx.user.id).order_by(Match.id))}
    ranked = []
    for job in ctx.db.scalars(select(Job).where(Job.user_id == ctx.user.id, Job.status == "active")):
        if job.id in applied:
            continue
        m = latest.get(job.id) or analysis.analyze_job(ctx, job)
        if m.score < min_score:
            continue
        rank, reasons, concerns = m.score, [], []
        if m.detail.get("explanation"):
            reasons.append(m.detail["explanation"])
        if p["remote_preference"] in ("remote", "hybrid", "onsite") and job.work_mode == p["remote_preference"]:
            rank += 3
            reasons.append(f"Matches your {job.work_mode} preference.")
        if job.salary_max and p.get("salary_min"):
            if job.salary_max >= p["salary_min"]:
                rank += 3
                reasons.append(f"Pay (up to ${job.salary_max:,}) meets your ${p['salary_min']:,} minimum.")
            else:
                rank -= 8
                concerns.append(f"Posted pay tops out at ${job.salary_max:,}, below your ${p['salary_min']:,} minimum.")
        age = _age_days(job.posted_at)
        if age is not None and age <= 14:
            rank += 2
            reasons.append(f"Posted {age} day(s) ago - early applicants get seen first.")
        t = trust_score({"description": job.description, "company": job.company, "salary_min": job.salary_min, "posted_at": job.posted_at,
                         "required_skills": job.required_skills, "preferred_skills": job.preferred_skills})
        if t["level"] != "high":
            rank -= 10 if t["level"] == "low" else 4
            concerns.append(f"Posting trust {t['score']}: {t['advice']}")
        missing = m.detail.get("missing_required", [])
        if missing:
            concerns.append("Missing required skills: " + ", ".join(missing[:4]) + ".")
        ranked.append({"job": {"id": job.id, "title": job.title, "company": job.company, "location": job.location, "work_mode": job.work_mode,
                               "source": job.source, "url": job.url},
                       "score": round(m.score, 1), "rank": round(rank, 1), "reasons": reasons, "concerns": concerns})
    ranked.sort(key=lambda r: -r["rank"])
    titles = p["target_titles"] or [p["headline"]] if (p["target_titles"] or p["headline"]) else []
    return {"recommendations": ranked[:limit], "considered": len(ranked),
            "suggested_searches": [t for t in titles if t][:3] + [f"{s}" for s in p["skills"][:2]]}
