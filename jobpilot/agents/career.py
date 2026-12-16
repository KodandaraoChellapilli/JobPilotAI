"""Career agent: coordinates the job search. It finds, ranks, prepares and drafts - it never submits or sends.

A run is a normal WorkflowRun (kind='career_agent'), so it is resumable, cancellable and visible in the UI,
and every consequential step lands in the Activity log."""
from __future__ import annotations

from urllib.parse import quote_plus

from sqlalchemy import select

from ..models import Application, InterviewSession, Job, Match, ResumeVersion, WorkflowRun
from ..services import ledger
from ..services.experience import total_years
from ..services.impact import skill_impact
from ..services.prefs import get_prefs
from . import analysis, application, discovery, interview, outreach, recommend, searches, tracker
from .base import AgentContext, AgentError

KIND = "career_agent"
STEPS = ["scan", "rank", "prepare_top", "followups", "brief"]


# ------------------------------------------------------------------ roadmap
def _target_jobs(ctx: AgentContext, profile: dict) -> tuple[list[Job], bool]:
    jobs = list(ctx.db.scalars(select(Job).where(Job.user_id == ctx.user.id)))
    words = {w for t in profile["target_titles"] for w in t.lower().split() if len(w) > 2 and w not in ("senior", "junior", "lead")}
    targeted = [j for j in jobs if words & set(j.title.lower().split())]
    return (targeted, True) if targeted else (jobs, False)


def roadmap(ctx: AgentContext) -> dict:
    """A phased learning plan ordered by measured impact on the user's own target postings."""
    p = ctx.profile_dict()
    jobs, targeted = _target_jobs(ctx, p)
    years = total_years(p["experience"])
    out = {"target_titles": p["target_titles"], "jobs_analyzed": len(jobs), "matched_target_titles": targeted,
           "years_experience": round(years, 1), "phases": [], "readiness": None, "strengths": []}
    if not jobs:
        out["note"] = "Search for jobs in your target role first - the roadmap is built from real postings."
        return out
    dicts = [analysis.job_dict(j) for j in jobs]
    impact = skill_impact(p, dicts, top=8)
    latest = {m.job_id: m for m in ctx.db.scalars(select(Match).where(Match.user_id == ctx.user.id).order_by(Match.id))}
    scores = [latest[j.id].score for j in jobs if j.id in latest]
    out["readiness"] = round(sum(scores) / len(scores), 1) if scores else None
    demand: dict[str, int] = {}
    for j in jobs:
        for s in set(j.required_skills + j.preferred_skills):
            demand[s] = demand.get(s, 0) + 1
    have = {s.lower() for s in p["skills"]}
    out["strengths"] = [{"skill": s, "share_pct": round(100 * n / len(jobs))} for s, n in sorted(demand.items(), key=lambda kv: -kv[1]) if s.lower() in have][:6]

    def item(r: dict) -> dict:
        s = r["skill"]
        return {"skill": s, "why": f"Asked for in {r['requested_in_jobs']} of {len(jobs)} target postings; would lift {r['jobs_improved']} match score(s) by {r['avg_gain']} points on average.",
                "project": f"Build a small, real project that uses {s}, publish it, then add it to your Profile's projects.",
                "resources": [{"label": f"Search courses: {s}", "url": f"https://www.coursera.org/search?query={quote_plus(s)}"},
                              {"label": f"Search tutorials: {s}", "url": f"https://www.youtube.com/results?search_query={quote_plus(s + ' tutorial')}"}]}

    for name, when, chunk in (("Now", "next 4 weeks", impact[:2]), ("Next", "1-3 months", impact[2:5]), ("Later", "3-6 months", impact[5:8])):
        if chunk:
            out["phases"].append({"name": name, "timeframe": when, "items": [item(r) for r in chunk]})
    needed = [j.min_years for j in jobs if j.min_years]
    if needed and years < sum(needed) / len(needed):
        out["experience_gap"] = f"Target postings ask for about {sum(needed) / len(needed):.0f} years; your profile shows {years:.1f}. Lead with scope and ownership, and include real projects."
    return out


# ------------------------------------------------------------------ brief: what should I do next?
def brief(ctx: AgentContext) -> dict:
    p = ctx.profile_dict()
    apps = list(ctx.db.scalars(select(Application).where(Application.user_id == ctx.user.id)))
    events = interview.upcoming(ctx, 14)
    follow = tracker.due_followups(ctx)
    recs = recommend.recommend(ctx, limit=3)["recommendations"]
    actions: list[dict] = []

    def add(priority, kind, text, tab):
        actions.append({"priority": priority, "type": kind, "text": text, "tab": tab})

    for e in events[:3]:
        who = f" with {e['job']['company']}" if e["job"] else ""
        add(1, "interview", f"Prepare for your {e['kind']}{who} in {max(round(e['in_hours']), 0)} hours.", "interviews")
    for a in apps:
        job = ctx.db.get(Job, a.job_id)
        if a.status == "needs_info":
            add(2, "application", f"Answer the open questions for {job.title} at {job.company}.", "applications")
        elif a.status == "awaiting_approval":
            add(2, "application", f"Review and approve your application to {job.company} ({job.title}).", "applications")
        elif a.status in ("needs_verification", "needs_manual"):
            add(2, "application", f"Finish or verify the submission to {job.company}.", "applications")
    for a in follow[:3]:
        add(3, "followup", f"Follow up with {ctx.db.get(Job, a.job_id).company}.", "applications")
    for r in recs:
        add(4, "apply", f"Apply to {r['job']['title']} at {r['job']['company']} ({r['score']:.0f}% match).", "jobs")
    if not p["experience"]:
        add(1, "profile", "Add your work experience - everything else is built from it.", "profile")
    if not ctx.db.scalar(select(ResumeVersion.id).where(ResumeVersion.user_id == ctx.user.id).limit(1)):
        add(5, "resume", "Build your base resume and check its ATS score.", "studio")
    if apps and not ctx.db.scalar(select(InterviewSession.id).where(InterviewSession.user_id == ctx.user.id).limit(1)):
        add(5, "practice", "Run a mock interview while your applications are out.", "interviews")
    rm = roadmap(ctx)
    learn = [i["skill"] for ph in rm["phases"][:1] for i in ph["items"]]
    if learn:
        add(6, "learning", "Start learning: " + ", ".join(learn) + ".", "career")
    actions.sort(key=lambda a: a["priority"])
    return {"actions": actions[:10], "skills_to_learn": learn, "readiness": rm["readiness"],
            "progress": {"applications": len(apps), "submitted": sum(1 for a in apps if any(t["event"] == "submitted" for t in a.timeline)),
                         "interviews_upcoming": len(events), "followups_due": len(follow)}}


# ------------------------------------------------------------------ background run
def create_run(ctx: AgentContext) -> WorkflowRun:
    ctx.profile()
    ledger.check_limit(ctx.db, ctx.user, "career_agent_runs")
    prefs = get_prefs(ctx.db, ctx.user.id)
    run = WorkflowRun(user_id=ctx.user.id, kind=KIND, status="queued", params=prefs, state={}, steps=[{"name": n, "status": "pending"} for n in STEPS])
    ctx.db.add(run)
    ctx.db.flush()
    ledger.audit(ctx.db, ctx.user.id, "career_agent_started", actor="agent:career", run_id=run.id, auto_prepare=prefs["auto_prepare"])
    return run


def _state(run: WorkflowRun, **kw) -> None:
    run.state = {**run.state, **kw}


def step_scan(ctx: AgentContext, run: WorkflowRun) -> str:
    found, errors = 0, []
    for res in searches.run_all(ctx):
        found += res["new"]
        errors += res["errors"]
    for title in ctx.profile_dict()["target_titles"][:3]:
        res = discovery.discover(ctx, title)
        found += len(res["new"])
        errors += res["errors"]
        for job in res["new"]:
            analysis.analyze_job(ctx, job)
    errors = list(dict.fromkeys(errors))
    _state(run, new_jobs=found, source_errors=errors)
    return f"{found} new jobs" + (f"; source problems: {'; '.join(errors)[:200]}" if errors else "")


def step_rank(ctx: AgentContext, run: WorkflowRun) -> str:
    recs = recommend.recommend(ctx, limit=20, min_score=run.params["min_score"])["recommendations"]
    _state(run, ranked=[{"job_id": r["job"]["id"], "title": r["job"]["title"], "company": r["job"]["company"], "score": r["score"]} for r in recs])
    return f"{len(recs)} jobs at or above {run.params['min_score']}"


def step_prepare_top(ctx: AgentContext, run: WorkflowRun) -> str:
    if not run.params["auto_prepare"]:
        _state(run, prepared=[])
        return "skipped (auto-prepare is off in your preferences)"
    prepared, stopped = [], ""
    for r in run.state.get("ranked", [])[: run.params["max_per_run"]]:
        try:
            a = application.prepare(ctx, ctx.db.get(Job, r["job_id"]))
            prepared.append(a.id)
        except application.DuplicateApplication:
            continue
        except ledger.LimitExceeded as exc:
            stopped = str(exc)
            ledger.notify(ctx.db, ctx.user.id, "limit_reached", stopped)
            break
    _state(run, prepared=prepared)
    return f"{len(prepared)} prepared for your approval" + (f"; stopped: {stopped}" if stopped else "")


def step_followups(ctx: AgentContext, run: WorkflowRun) -> str:
    drafts = []
    for a in tracker.due_followups(ctx)[:5]:
        try:
            d = outreach.draft(ctx, a, "follow_up")
        except (AgentError, ledger.LimitExceeded):
            continue
        drafts.append({"application_id": a.id, "text": d["text"]})
    _state(run, followup_drafts=drafts)
    return f"{len(drafts)} follow-up draft(s) ready to review"


def step_brief(ctx: AgentContext, run: WorkflowRun) -> str:
    b = brief(ctx)
    s = run.state
    summary = f"{s.get('new_jobs', 0)} new jobs, {len(s.get('ranked', []))} strong matches, {len(s.get('prepared', []))} applications awaiting approval"
    _state(run, brief=b, summary=summary)
    ledger.audit(ctx.db, ctx.user.id, "career_agent_completed", actor="agent:career", run_id=run.id, summary=summary)
    return summary


HANDLERS = {"scan": step_scan, "rank": step_rank, "prepare_top": step_prepare_top, "followups": step_followups, "brief": step_brief}
