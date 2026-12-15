"""Analysis agent: score and explain how a job fits the candidate."""
from __future__ import annotations

from ..models import Job, Match
from ..services.matching import score_match
from ..services import ledger
from .base import AgentContext

_JOB_FIELDS = ("title", "location", "work_mode", "required_skills", "preferred_skills", "min_years", "salary_min", "salary_max")


def job_dict(job: Job) -> dict:
    from ..services.job_analysis import detect_flags
    d = {k: getattr(job, k) for k in _JOB_FIELDS}
    d["flags"] = detect_flags(job.description)
    return d


def analyze_job(ctx: AgentContext, job: Job) -> Match:
    detail = score_match(ctx.profile_dict(), job_dict(job))
    m = Match(user_id=ctx.user.id, job_id=job.id, score=detail["score"], detail=detail)
    ctx.db.add(m)
    ctx.db.flush()
    ctx.audit("analysis", "job_scored", job_id=job.id, score=detail["score"])
    if detail["score"] >= ctx.settings.high_match_threshold:
        ledger.notify(ctx.db, ctx.user.id, "high_match", f"{job.title} at {job.company} is a {detail['score']:.0f}% match")
    return m


def latest_match(ctx: AgentContext, job_id: int) -> Match | None:
    return (ctx.db.query(Match).filter_by(user_id=ctx.user.id, job_id=job_id).order_by(Match.id.desc()).first())
