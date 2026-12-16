"""Career-platform endpoints: billing, resume studio, interviews, career agent, market intelligence.
Kept separate from routes.py (core job-search flow) so each file stays readable."""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response
from sqlalchemy import select

from .. import models as M
from ..agents import career, orchestrator
from ..agents import interview as iv
from ..agents import linkedin as linkedin_agent
from ..agents import resume as resume_agent
from ..agents.base import AgentContext, AgentError
from ..services import ats as ats_svc
from ..services import dashboard as dashboard_svc
from ..services import docs
from ..services import market
from ..services import billing as billing_svc
from ..services import ledger
from . import schemas as S
from .deps import get_ctx, get_db

pro = APIRouter(prefix="/api")


def _billing(request: Request) -> billing_svc.Billing:
    return request.app.state.billing


def _billing_call(fn, *a):
    try:
        return fn(*a)
    except billing_svc.NotConfigured as exc:
        raise HTTPException(503, str(exc)) from None
    except billing_svc.BillingError as exc:
        raise HTTPException(400, str(exc)) from None


# ------------------------------------------------------------------ billing
@pro.get("/billing")
def billing_status(request: Request, ctx: AgentContext = Depends(get_ctx)):
    return {**_billing(request).summary(ctx.db, ctx.user), "usage": ledger.usage_summary(ctx.db, ctx.user)}


@pro.post("/billing/checkout")
def billing_checkout(body: S.CheckoutIn, request: Request, ctx: AgentContext = Depends(get_ctx)):
    url = _billing_call(_billing(request).checkout, ctx.db, ctx.user, body.plan)
    ctx.db.commit()                       # keep the Stripe customer id we just created even if the user abandons checkout
    return {"url": url}


@pro.post("/billing/portal")
def billing_portal(request: Request, ctx: AgentContext = Depends(get_ctx)):
    return {"url": _billing_call(_billing(request).portal, ctx.db, ctx.user)}


@pro.post("/billing/webhook")
async def billing_webhook(request: Request, db=Depends(get_db)):
    """Called by Stripe. Authenticated by signature only; unsigned or stale requests are rejected."""
    b = _billing(request)
    payload = await request.body()
    event = _billing_call(b.verify, payload, request.headers.get("stripe-signature", ""))
    return {"received": True, "result": b.handle_event(db, event)}


# ------------------------------------------------------------------ application preferences
@pro.get("/application-preferences")
def get_application_preferences(ctx: AgentContext = Depends(get_ctx)):
    from ..services.prefs import get_prefs
    return get_prefs(ctx.db, ctx.user.id)


@pro.put("/application-preferences")
def put_application_preferences(body: S.ApplyPrefsIn, ctx: AgentContext = Depends(get_ctx)):
    from ..services.prefs import set_prefs
    prefs = set_prefs(ctx.db, ctx.user.id, **body.model_dump(exclude_none=True))
    ledger.audit(ctx.db, ctx.user.id, "preferences_updated", **prefs)
    return prefs


def _owned(ctx: AgentContext, model, id_: int):
    obj = ctx.db.get(model, id_)
    if obj is None or obj.user_id != ctx.user.id:
        raise HTTPException(404, f"{model.__name__} not found")
    return obj


def _agent(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except AgentError as exc:
        raise HTTPException(404 if "not found" in str(exc).lower() else 400, str(exc)) from None


def _resume_out(r: M.ResumeVersion, full: bool = False) -> dict:
    d = {"id": r.id, "job_id": r.job_id, "label": r.label, "approved": r.approved, "report": r.report, "created_at": r.created_at,
         "template": (r.content or {}).get("template", "classic")}
    if full:
        d.update(content=r.content, text=r.text)
    return d


def _job_dict(db, rv: M.ResumeVersion, job_id: int | None, user_id: int) -> dict | None:
    jid = job_id or rv.job_id
    j = db.get(M.Job, jid) if jid else None
    if j is not None and j.user_id != user_id:
        raise HTTPException(404, "Job not found")
    return {"required_skills": j.required_skills, "preferred_skills": j.preferred_skills, "description": j.description, "title": j.title} if j else None


# ------------------------------------------------------------------ resume studio
@pro.get("/resume-templates")
def resume_templates():
    return [{"id": k, "description": v} for k, v in docs.TEMPLATES.items()]


@pro.post("/resumes", status_code=201)
def create_resume(body: S.ResumeCreateIn, ctx: AgentContext = Depends(get_ctx)):
    """Build a resume from your profile - tailored to a job if job_id is given, otherwise a base resume."""
    if body.template not in docs.TEMPLATES:
        raise HTTPException(400, f"template must be one of {', '.join(docs.TEMPLATES)}")
    job = _owned(ctx, M.Job, body.job_id) if body.job_id else None
    rv = _agent(resume_agent.tailor, ctx, job, body.label)
    rv.content = {**rv.content, "template": body.template}
    return _resume_out(rv, True)


@pro.put("/resumes/{rid}")
def edit_resume(rid: int, body: S.ResumeEditIn, ctx: AgentContext = Depends(get_ctx)):
    rv = _owned(ctx, M.ResumeVersion, rid)
    changes = body.model_dump(exclude={"label"}, exclude_unset=True)
    if "experience" in changes:
        changes["experience"] = [e.model_dump() for e in body.experience or []]
    if changes.get("template") and changes["template"] not in docs.TEMPLATES:
        raise HTTPException(400, f"template must be one of {', '.join(docs.TEMPLATES)}")
    return _resume_out(_agent(resume_agent.edit, ctx, rv, changes, body.label), True)


@pro.get("/resumes/{rid}/ats")
def resume_ats(rid: int, job_id: int | None = None, ctx: AgentContext = Depends(get_ctx)):
    """ATS compatibility score + keyword analysis, optionally against a specific job."""
    rv = _owned(ctx, M.ResumeVersion, rid)
    ledger.check_limit(ctx.db, ctx.user, "ats_checks")
    job = _job_dict(ctx.db, rv, job_id, ctx.user.id)
    res = ats_svc.ats_score(rv.content, rv.text, job)
    rv.report = {**rv.report, "ats": res["score"]}
    ledger.audit(ctx.db, ctx.user.id, "ats_checked", actor="user", resume_id=rv.id, score=res["score"], grade=res["grade"], job=(job or {}).get("title", ""))
    return res


@pro.get("/resumes/{a}/compare-detail/{b}")
def compare_detail(a: int, b: int, ctx: AgentContext = Depends(get_ctx)):
    return resume_agent.structured_compare(_owned(ctx, M.ResumeVersion, a), _owned(ctx, M.ResumeVersion, b))


@pro.get("/resumes/{rid}/export")
def export_resume(rid: int, format: str = "md", template: str = "", ctx: AgentContext = Depends(get_ctx)):
    """Download as md, txt, html, pdf or docx."""
    rv = _owned(ctx, M.ResumeVersion, rid)
    if format not in ("md", "txt", "html", "pdf", "docx"):
        raise HTTPException(400, "format must be md, txt, html, pdf or docx")
    ledger.check_limit(ctx.db, ctx.user, "exports")
    tpl = template or (rv.content or {}).get("template", "classic")
    ledger.audit(ctx.db, ctx.user.id, "resume_exported", resume_id=rv.id, format=format)
    name = f'attachment; filename="resume-{rid}.{format}"'
    if format in ("md", "txt"):
        return PlainTextResponse(rv.text, headers={"Content-Disposition": name})
    if format == "html":
        return HTMLResponse(docs.render_html(rv.text, tpl, rv.content))
    if format == "pdf":
        return Response(docs.to_pdf(rv.content), media_type="application/pdf", headers={"Content-Disposition": name})
    return Response(docs.to_docx(rv.content), headers={"Content-Disposition": name},
                    media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


# ------------------------------------------------------------------ LinkedIn
@pro.post("/linkedin/analyze")
def linkedin_analyze(body: S.TextIn, ctx: AgentContext = Depends(get_ctx)):
    ledger.check_limit(ctx.db, ctx.user, "linkedin_tools")
    res = _agent(linkedin_agent.analyze, ctx, body.text)
    ledger.audit(ctx.db, ctx.user.id, "linkedin_analyzed", actor="agent:linkedin", score=res["score"])
    return res


@pro.post("/linkedin/to-profile")
def linkedin_to_profile(body: S.TextIn, ctx: AgentContext = Depends(get_ctx)):
    """LinkedIn text -> DRAFT profile (not saved until you review and save it)."""
    ledger.check_limit(ctx.db, ctx.user, "linkedin_tools")
    draft = _agent(linkedin_agent.to_profile, body.text)
    ledger.audit(ctx.db, ctx.user.id, "linkedin_converted", actor="agent:linkedin", skills=len(draft["skills"]), roles=len(draft["experience"]))
    return draft


# ------------------------------------------------------------------ interviews
@pro.post("/interviews", status_code=201)
def start_interview(body: S.InterviewStartIn, ctx: AgentContext = Depends(get_ctx)):
    job = _owned(ctx, M.Job, body.job_id) if body.job_id else None
    return iv.session_out(_agent(iv.start_session, ctx, body.kind, job, body.count))


@pro.get("/interviews")
def list_interviews(ctx: AgentContext = Depends(get_ctx)):
    rows = ctx.db.scalars(select(M.InterviewSession).where(M.InterviewSession.user_id == ctx.user.id).order_by(M.InterviewSession.id.desc()).limit(50)).all()
    return [iv.session_out(r) for r in rows]


@pro.get("/interviews/analytics")
def interview_analytics(ctx: AgentContext = Depends(get_ctx)):
    return iv.analytics(ctx)


@pro.post("/interviews/star-assist")
def interview_star(body: S.StarIn, ctx: AgentContext = Depends(get_ctx)):
    return _agent(iv.star_assist, ctx, body.question, body.notes)


@pro.post("/interviews/buddy")
def interview_buddy(body: S.BuddyIn, ctx: AgentContext = Depends(get_ctx)):
    return _agent(iv.buddy, ctx, body.question, body.partial, body.seconds)


@pro.post("/interviews/events", status_code=201)
def schedule_interview(body: S.EventIn, ctx: AgentContext = Depends(get_ctx)):
    return iv.event_out(ctx, _agent(iv.schedule, ctx, body.application_id, body.starts_at, body.kind, body.location, body.notes))


@pro.get("/interviews/events")
def list_events(days: int = 90, ctx: AgentContext = Depends(get_ctx)):
    iv.send_due_reminders(ctx)
    return iv.upcoming(ctx, min(days, 365))


@pro.delete("/interviews/events/{eid}", status_code=204)
def delete_event(eid: int, ctx: AgentContext = Depends(get_ctx)):
    ev = _owned(ctx, M.InterviewEvent, eid)
    ledger.audit(ctx.db, ctx.user.id, "interview_event_removed", event_id=eid)
    ctx.db.delete(ev)


@pro.get("/interviews/events/{eid}.ics")
def event_ics(eid: int, ctx: AgentContext = Depends(get_ctx)):
    ev = _owned(ctx, M.InterviewEvent, eid)
    return Response(iv.to_ics(ctx, ev), media_type="text/calendar", headers={"Content-Disposition": f'attachment; filename="interview-{eid}.ics"'})


@pro.get("/interviews/{sid}")
def get_interview(sid: int, ctx: AgentContext = Depends(get_ctx)):
    return iv.session_out(_owned(ctx, M.InterviewSession, sid))


@pro.post("/interviews/{sid}/answer")
def answer_interview(sid: int, body: S.AnswerIn, ctx: AgentContext = Depends(get_ctx)):
    s = _owned(ctx, M.InterviewSession, sid)
    fb = _agent(iv.answer_turn, ctx, s, body.index, body.answer)
    return {"feedback": fb, "session": iv.session_out(s)}


# ------------------------------------------------------------------ career agent & intelligence
@pro.post("/career/agent/run", status_code=202)
def run_career_agent(request: Request, bg: BackgroundTasks, ctx: AgentContext = Depends(get_ctx)):
    """Start a background run: scan sources, rank, optionally prepare applications, draft follow-ups. Never submits."""
    from .routes import _run_in_background, _run_out
    run = _agent(career.create_run, ctx)
    ctx.db.commit()                       # the background task opens its own session
    bg.add_task(_run_in_background, request.app, ctx.user.id, run.id)
    return _run_out(run)


@pro.get("/career/brief")
def career_brief(ctx: AgentContext = Depends(get_ctx)):
    if ctx.db.scalar(select(M.Profile.id).where(M.Profile.user_id == ctx.user.id)) is None:     # new user: a next step, not an error
        return {"actions": [{"priority": 1, "type": "profile", "text": "Create your candidate profile - everything else is built from it.", "tab": "profile"}],
                "skills_to_learn": [], "readiness": None, "progress": {"applications": 0, "submitted": 0, "interviews_upcoming": 0, "followups_due": 0}}
    return _agent(career.brief, ctx)


@pro.get("/career/roadmap")
def career_roadmap(ctx: AgentContext = Depends(get_ctx)):
    return _agent(career.roadmap, ctx)


@pro.get("/career/salary")
def career_salary(title: str = "", location: str = "", ctx: AgentContext = Depends(get_ctx)):
    p = ctx.db.scalar(select(M.Profile).where(M.Profile.user_id == ctx.user.id))
    title = title.strip() or ((p.target_titles or [p.headline]) if p else [""])[0]
    if not title:
        raise HTTPException(400, "Give a job title, or add a target title to your profile.")
    return market.salary_estimate(ctx.db, ctx.user.id, title[:200], location[:200], p.salary_min if p else None)


@pro.get("/career/company")
def career_company(name: str, ctx: AgentContext = Depends(get_ctx)):
    if not name.strip():
        raise HTTPException(400, "Company name is required.")
    return market.company_research(ctx.db, ctx.user.id, name[:200])


@pro.get("/dashboard")
def dashboard(ctx: AgentContext = Depends(get_ctx)):
    iv.send_due_reminders(ctx)
    return dashboard_svc.overview(ctx)
