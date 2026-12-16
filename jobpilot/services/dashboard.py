"""One call for the dashboard: discovery, pipeline, interviews, agent status and resume performance."""
from __future__ import annotations

from sqlalchemy import select

from ..agents import interview, tracker
from ..agents.base import AgentContext
from ..models import Application, AuditLog, Job, Match, ResumeVersion, SavedSearch, WorkflowRun

_RESPONDED = ("interview", "offer", "rejected")


def _submitted(a: Application) -> bool:
    return any(t["event"] == "submitted" for t in a.timeline)


def overview(ctx: AgentContext) -> dict:
    db, uid = ctx.db, ctx.user.id
    jobs = list(db.scalars(select(Job).where(Job.user_id == uid)))
    best = {m.job_id: m.score for m in db.scalars(select(Match).where(Match.user_id == uid).order_by(Match.id))}
    apps = list(db.scalars(select(Application).where(Application.user_id == uid)))
    resumes = list(db.scalars(select(ResumeVersion).where(ResumeVersion.user_id == uid)))
    by_template: dict[str, dict] = {}
    rmap = {r.id: r for r in resumes}
    for a in apps:
        r = rmap.get(a.resume_version_id)
        if not r or not _submitted(a):
            continue
        d = by_template.setdefault((r.content or {}).get("template", "classic"), {"submitted": 0, "responses": 0, "interviews": 0})
        d["submitted"] += 1
        d["responses"] += a.status in _RESPONDED
        d["interviews"] += a.status in ("interview", "offer")
    runs = list(db.scalars(select(WorkflowRun).where(WorkflowRun.user_id == uid).order_by(WorkflowRun.id.desc()).limit(3)))
    ats = [r.report["ats"] for r in resumes if isinstance((r.report or {}).get("ats"), int)]
    an = interview.analytics(ctx)
    return {
        "discovery": {"jobs": len(jobs), "scored": len(best), "strong_matches": sum(1 for s in best.values() if s >= ctx.settings.high_match_threshold),
                      "average_match": round(sum(best.values()) / len(best), 1) if best else None,
                      "saved_searches": len(list(db.scalars(select(SavedSearch.id).where(SavedSearch.user_id == uid))))},
        "pipeline": tracker.analytics(ctx)["confirmed"],
        "upcoming_interviews": interview.upcoming(ctx, 60)[:5],
        "practice": {"sessions": an["sessions"], "answers": an["answers"], "average": an["average"], "weakest_area": an["weakest_area"]},
        "agent_runs": [{"id": r.id, "kind": r.kind, "status": r.status, "summary": (r.state or {}).get("summary", ""), "updated_at": r.updated_at} for r in runs],
        "recent_activity": [{"actor": x.actor, "action": x.action, "at": x.created_at}
                            for x in db.scalars(select(AuditLog).where(AuditLog.user_id == uid).order_by(AuditLog.id.desc()).limit(6))],
        "resumes": {"versions": len(resumes), "best_ats": max(ats) if ats else None, "performance_by_template": by_template},
    }
