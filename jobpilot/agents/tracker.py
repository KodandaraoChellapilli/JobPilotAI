"""Tracker agent: manual status changes, reminders, and analytics (confirmed facts vs. estimates)."""
from __future__ import annotations

from collections import Counter
from datetime import date

from sqlalchemy import select

from ..models import Application, Job, Match, Notification, Profile
from ..services import ledger
from ..services.matching import WEIGHTS  # noqa: F401
from .application import TERMINAL, _log
from .base import AgentContext, AgentError

# manual outcome updates are only allowed once an application was really submitted
_OUTCOMES = {"interview", "offer", "rejected", "withdrawn"}
_AFTER_SUBMIT = {"submitted", "interview", "offer", "rejected", "withdrawn"}


def update_status(ctx: AgentContext, app: Application, status: str) -> Application:
    if status not in _OUTCOMES:
        raise AgentError(f"Status must be one of: {', '.join(sorted(_OUTCOMES))}")
    if app.status not in _AFTER_SUBMIT:
        raise AgentError("Outcome statuses only apply after an application is submitted.")
    app.status = status
    _log(app, f"status_{status}")
    ctx.audit("tracker", "status_updated", application_id=app.id, status=status)
    return app


def set_notes(app: Application, notes: str | None, follow_up_date: str | None) -> None:
    if notes is not None:
        app.notes = notes
    if follow_up_date is not None:
        if follow_up_date:
            date.fromisoformat(follow_up_date)  # validate
        app.follow_up_date = follow_up_date


def due_followups(ctx: AgentContext) -> list[Application]:
    today = date.today().isoformat()
    apps = ctx.db.scalars(select(Application).where(Application.user_id == ctx.user.id, Application.follow_up_date != "")).all()
    return [a for a in apps if a.follow_up_date <= today and a.status not in TERMINAL]


def analytics(ctx: AgentContext) -> dict:
    db, uid = ctx.db, ctx.user.id
    jobs = db.scalars(select(Job).where(Job.user_id == uid)).all()
    apps = db.scalars(select(Application).where(Application.user_id == uid)).all()
    matches = db.scalars(select(Match).where(Match.user_id == uid)).all()
    best = {}
    for m in matches:
        best[m.job_id] = m.score
    submitted = [a for a in apps if any(t["event"] == "submitted" for t in a.timeline)]
    responded = [a for a in submitted if a.status in ("interview", "offer", "rejected")]
    interviewed = [a for a in submitted if a.status in ("interview", "offer")]
    dist = Counter()
    for sc in best.values():
        dist[f"{int(min(sc, 99.9) // 20) * 20}-{int(min(sc, 99.9) // 20) * 20 + 20}"] += 1
    skills = Counter(s for j in jobs for s in j.required_skills + j.preferred_skills)
    prof = db.query(Profile).filter_by(user_id=uid).one_or_none()  # a brand-new user has no profile yet
    have = {s.lower() for s in (prof.skills if prof else [])}
    gaps = [(s, n) for s, n in skills.most_common() if s.lower() not in have][:8]
    by_source: dict[str, dict] = {}
    for j in jobs:
        d = by_source.setdefault(j.source, {"jobs": 0, "avg_score": 0.0, "applications": 0, "_n": 0})
        d["jobs"] += 1
        if j.id in best:
            d["avg_score"] += best[j.id]
            d["_n"] += 1
    job_src = {j.id: j.source for j in jobs}
    for a in apps:
        by_source[job_src[a.job_id]]["applications"] += 1
    for d in by_source.values():
        n = d.pop("_n")
        d["avg_score"] = round(d["avg_score"] / n, 1) if n else None
    pct = lambda n, d: round(100 * n / d, 1) if d else None  # noqa: E731
    return {
        "confirmed": {
            "jobs_discovered": len(jobs), "jobs_scored": len(best),
            "applications_prepared": len(apps), "applications_submitted": len(submitted),
            "status_counts": dict(Counter(a.status for a in apps)),
            "response_rate_pct": pct(len(responded), len(submitted)),
            "interview_rate_pct": pct(len(interviewed), len(submitted)),
        },
        "match_score_distribution": dict(sorted(dist.items())),
        "job_source_performance": by_source,
        "most_requested_skills": skills.most_common(10),
        "missing_skill_recommendations": [{"skill": s, "requested_in_jobs": n} for s, n in gaps],
        "estimates": {"time_saved_minutes": len(apps) * 20, "basis": "ESTIMATE: 20 minutes per prepared application; not measured."},
    }
