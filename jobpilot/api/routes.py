from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, PlainTextResponse
from sqlalchemy import delete, select

from .. import models as M
from ..agents import application as app_agent
from ..agents import analysis, discovery, interview, orchestrator, outreach, resume as resume_agent, searches as search_agent, tracker
from ..agents.base import AgentContext, AgentError
from ..agents.profile import parse_resume_text
from ..services import ledger
from ..services.billing import BillingError
from ..services.answer_feedback import grade_answer
from ..services.evidence import build_evidence
from ..services.impact import skill_impact
from ..services.trust import trust_score
from ..services.security import hash_password, make_token, verify_password
from ..services.skills import canonical
from . import schemas as S
from .deps import get_ctx, get_db

router = APIRouter(prefix="/api")


def _http(exc: AgentError) -> HTTPException:
    code = 404 if "not found" in str(exc).lower() else 409 if isinstance(exc, app_agent.DuplicateApplication) else 400
    return HTTPException(code, str(exc))


def _owned(ctx: AgentContext, model, id_: int):
    obj = ctx.db.get(model, id_)
    if obj is None or obj.user_id != ctx.user.id:
        raise HTTPException(404, f"{model.__name__} not found")
    return obj


def job_out(job: M.Job, match: M.Match | None = None, full: bool = False) -> dict:
    d = {"id": job.id, "title": job.title, "company": job.company, "location": job.location, "work_mode": job.work_mode,
         "salary_min": job.salary_min, "salary_max": job.salary_max, "url": job.url, "source": job.source, "seen_in": job.seen_in,
         "required_skills": job.required_skills, "preferred_skills": job.preferred_skills, "min_years": job.min_years,
         "bookmarked": job.bookmarked, "status": job.status, "posted_at": job.posted_at, "employment_type": job.employment_type,
         "score": match.score if match else None, "match": match.detail if match and full else None,
         "trust": trust_score({"description": job.description, "company": job.company, "salary_min": job.salary_min,
                               "posted_at": job.posted_at, "required_skills": job.required_skills, "preferred_skills": job.preferred_skills})}
    if full:
        d["description"] = job.description
    return d


def app_out(a: M.Application, job: M.Job | None = None) -> dict:
    return {"id": a.id, "job_id": a.job_id, "status": a.status, "resume_version_id": a.resume_version_id,
            "cover_letter": a.cover_letter, "answers": a.answers, "missing_info": a.missing_info,
            "confirmation_ref": a.confirmation_ref, "notes": a.notes, "follow_up_date": a.follow_up_date,
            "timeline": a.timeline, "job": {"title": job.title, "company": job.company, "url": job.url} if job else None,
            "updated_at": a.updated_at}


def resume_out(r: M.ResumeVersion, full: bool = False) -> dict:
    d = {"id": r.id, "job_id": r.job_id, "label": r.label, "approved": r.approved, "report": r.report, "created_at": r.created_at}
    if full:
        d.update(content=r.content, text=r.text)
    return d


# ------------------------------------------------------------------ auth / account
@router.get("/storage")
def storage(request: Request):
    s = request.app.state.settings
    return {"temporary": s.serverless and s.database_url.startswith("sqlite")}


@router.get("/health")
def health(request: Request):
    return {"status": "ok", "llm": request.app.state.llm.name, "sources": [s.name for s in request.app.state.sources]}


@router.post("/auth/register", status_code=201)
def register(body: S.Credentials, request: Request, db=Depends(get_db)):
    email = body.email.lower().strip()
    ip = request.client.host if request.client else "?"
    if request.app.state.register_limiter.blocked(ip):
        raise HTTPException(429, "Too many sign-ups from this address. Try again later.")
    request.app.state.register_limiter.record(ip)
    if db.scalar(select(M.User).where(M.User.email == email)):
        raise HTTPException(409, "That email is already registered.")
    u = M.User(email=email, password_hash=hash_password(body.password))
    db.add(u)
    db.flush()
    ledger.audit(db, u.id, "registered", actor="user")
    s = request.app.state.settings
    return {"token": make_token(u.id, s.secret_key, s.token_ttl_seconds), "email": u.email}


@router.post("/auth/login")
def login(body: S.Credentials, request: Request, db=Depends(get_db)):
    email = body.email.lower().strip()
    lim = request.app.state.login_limiter
    if lim.blocked(email):
        raise HTTPException(429, "Too many failed sign-in attempts. Please wait a few minutes and try again.")
    u = db.scalar(select(M.User).where(M.User.email == email))
    if not u or not verify_password(body.password, u.password_hash):
        lim.record(email)
        raise HTTPException(401, "Invalid email or password.")
    lim.reset(email)
    s = request.app.state.settings
    return {"token": make_token(u.id, s.secret_key, s.token_ttl_seconds), "email": u.email}


@router.get("/me")
def me(ctx: AgentContext = Depends(get_ctx)):
    return {"email": ctx.user.email, "plan": ledger.plan_of(ctx.user), "usage": ledger.usage_summary(ctx.db, ctx.user)}


@router.delete("/account", status_code=204)
def delete_account(request: Request, ctx: AgentContext = Depends(get_ctx)):
    """Erase everything we hold about the user (README: users can delete their information)."""
    uid = ctx.user.id
    try:
        request.app.state.billing.cancel_for_deletion(ctx.db, ctx.user)   # never keep charging a deleted account
    except BillingError as exc:
        raise HTTPException(502, str(exc)) from None
    for model in (M.InterviewEvent, M.InterviewSession, M.Invoice, M.Subscription, M.UserSetting, M.SavedSearch, M.Notification, M.UsageRecord, M.Application, M.ResumeVersion, M.Match, M.Job, M.WorkflowRun, M.Profile, M.AuditLog):
        ctx.db.execute(delete(model).where(model.user_id == uid))
    ctx.db.delete(ctx.user)


@router.get("/audit")
def audit_log(limit: int = 100, ctx: AgentContext = Depends(get_ctx)):
    rows = ctx.db.scalars(select(M.AuditLog).where(M.AuditLog.user_id == ctx.user.id).order_by(M.AuditLog.id.desc()).limit(min(limit, 500))).all()
    return [{"at": r.created_at, "actor": r.actor, "action": r.action, "detail": r.detail} for r in rows]


@router.get("/notifications")
def notifications(ctx: AgentContext = Depends(get_ctx)):
    interview.send_due_reminders(ctx)                      # turn interviews starting soon into notifications (idempotent)
    rows = ctx.db.scalars(select(M.Notification).where(M.Notification.user_id == ctx.user.id).order_by(M.Notification.id.desc()).limit(50)).all()
    due = [{"kind": "follow_up", "message": f"Follow up on application #{a.id}"} for a in tracker.due_followups(ctx)]
    return {"items": [{"id": n.id, "kind": n.kind, "message": n.message, "read": n.read, "at": n.created_at} for n in rows], "due_followups": due}


# ------------------------------------------------------------------ profile
_PROFILE_FIELDS = [c.name for c in M.Profile.__table__.columns if c.name not in ("id", "user_id", "updated_at")]


@router.get("/profile")
def get_profile(ctx: AgentContext = Depends(get_ctx)):
    p = ctx.db.scalar(select(M.Profile).where(M.Profile.user_id == ctx.user.id))
    return {f: getattr(p, f) for f in _PROFILE_FIELDS} if p else None


@router.put("/profile")
def put_profile(body: S.ProfileIn, ctx: AgentContext = Depends(get_ctx)):
    p = ctx.db.scalar(select(M.Profile).where(M.Profile.user_id == ctx.user.id))
    if p is None:
        p = M.Profile(user_id=ctx.user.id)
        ctx.db.add(p)
    for k, v in body.model_dump(exclude_unset=True).items():
        if k == "skills" and v is not None:
            v = list(dict.fromkeys(canonical(s) for s in v if s.strip()))
        if k == "experience" and v is not None:
            v = [e.model_dump() for e in body.experience]      # keep defaults: exclude_unset would drop company/dates/bullets
        setattr(p, k, v)
    ledger.audit(ctx.db, ctx.user.id, "profile_updated", fields=list(body.model_dump(exclude_unset=True)))
    ctx.db.flush()
    return {f: getattr(p, f) for f in _PROFILE_FIELDS}


@router.post("/profile/parse-resume")
def parse_resume(body: S.ResumeText, ctx: AgentContext = Depends(get_ctx)):
    """Returns a DRAFT profile for the user to review - nothing is saved until they PUT /profile."""
    return parse_resume_text(body.text)


@router.post("/profile/parse-resume-file")
async def parse_resume_file(file: UploadFile = File(...), ctx: AgentContext = Depends(get_ctx)):
    """Import a resume from .pdf, .docx, .txt or .md. Returns a DRAFT profile for review."""
    from ..services import docs
    raw = await file.read(5_000_001)          # never buffer more than the limit
    if len(raw) > 5_000_000:
        raise HTTPException(413, "File too large (limit 5 MB)")
    name = (file.filename or "").lower()
    if not name.endswith((".pdf", ".docx", ".txt", ".md")):
        raise HTTPException(415, "Supported resume files: .pdf, .docx, .txt, .md")
    try:
        text = docs.extract_text(name, raw)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    ledger.audit(ctx.db, ctx.user.id, "resume_imported", format=name.rsplit(".", 1)[-1], chars=len(text))
    return parse_resume_text(text)


# ------------------------------------------------------------------ jobs
@router.post("/jobs/search")
def search_jobs(body: S.SearchIn, ctx: AgentContext = Depends(get_ctx)):
    try:
        ctx.profile()
    except AgentError as e:
        raise _http(e) from None
    res = discovery.discover(ctx, body.query, body.location, body.remote, body.sources)
    out = [job_out(j, analysis.analyze_job(ctx, j)) for j in res["new"]]
    out.sort(key=lambda j: -(j["score"] or 0))
    ctx.db.add(M.AuditLog(user_id=ctx.user.id, actor="user", action="search", detail=body.model_dump()))
    return {"new": out, "duplicates_skipped": res["duplicates"], "source_errors": res["errors"]}


@router.post("/jobs/import", status_code=201)
def import_job(body: S.ImportJob, ctx: AgentContext = Depends(get_ctx)):
    job = discovery.import_job(ctx, body.title, body.company, body.description, body.location, body.url)
    m = analysis.latest_match(ctx, job.id)
    if m is None:
        try:
            m = analysis.analyze_job(ctx, job)
        except AgentError:
            m = None
    return job_out(job, m, full=True)


@router.get("/jobs")
def list_jobs(min_score: float = 0, bookmarked: bool | None = None, q: str = "", location: str = "", work_mode: str = "", source: str = "",
              salary_min: int = 0, employment_type: str = "", skill: str = "", posted_within_days: int = 0, sort: str = "score",
              limit: int = 200, offset: int = 0, ctx: AgentContext = Depends(get_ctx)):
    """Search and filter the user's stored jobs. sort: score | salary | newest."""
    from datetime import date, datetime, timedelta
    jobs = ctx.db.scalars(select(M.Job).where(M.Job.user_id == ctx.user.id)).all()
    latest: dict[int, M.Match] = {}          # one query for all matches instead of one per job
    for m in ctx.db.scalars(select(M.Match).where(M.Match.user_id == ctx.user.id).order_by(M.Match.id)).all():
        latest[m.job_id] = m
    cutoff = (date.today() - timedelta(days=posted_within_days)).isoformat() if posted_within_days else ""
    out = []
    for j in jobs:
        if bookmarked is not None and j.bookmarked != bookmarked:
            continue
        hay = f"{j.title} {j.company} {j.description}".lower()
        if q and not all(t in hay for t in q.lower().split()):
            continue
        if location and location.lower() not in j.location.lower() and not (j.work_mode == "remote" and "remote" in location.lower()):
            continue
        if work_mode and j.work_mode != work_mode:
            continue
        if source and source != j.source and source not in j.seen_in:
            continue
        if salary_min and not ((j.salary_max or j.salary_min or 0) >= salary_min):
            continue
        if employment_type and employment_type.lower() not in (j.employment_type or "").lower():
            continue
        if skill and skill.lower() not in {x.lower() for x in j.required_skills + j.preferred_skills}:
            continue
        if cutoff and not (j.posted_at[:10] >= cutoff):
            continue
        m = latest.get(j.id)
        if (m.score if m else 0) >= min_score:
            out.append(job_out(j, m))
    key = {"salary": lambda j: -(j["salary_max"] or j["salary_min"] or 0), "newest": lambda j: "".join(chr(255 - ord(c)) for c in (j.get("posted_at") or "0"))}
    out.sort(key=key.get(sort, lambda j: -(j["score"] or 0)))
    return out[max(offset, 0): max(offset, 0) + min(max(limit, 1), 500)]


@router.get("/jobs/recommendations")
def job_recommendations(limit: int = 10, min_score: float = 0, ctx: AgentContext = Depends(get_ctx)):
    """AI-ranked jobs you have not applied to yet, each with the reasons and concerns behind its rank."""
    from ..agents import recommend
    try:
        return recommend.recommend(ctx, min(limit, 50), min_score)
    except AgentError as e:
        raise _http(e) from None


@router.get("/jobs/{job_id}")
def get_job(job_id: int, ctx: AgentContext = Depends(get_ctx)):
    j = _owned(ctx, M.Job, job_id)
    return job_out(j, analysis.latest_match(ctx, j.id), full=True)


@router.post("/jobs/{job_id}/rescore")
def rescore(job_id: int, ctx: AgentContext = Depends(get_ctx)):
    j = _owned(ctx, M.Job, job_id)
    try:
        return job_out(j, analysis.analyze_job(ctx, j), full=True)
    except AgentError as e:
        raise _http(e) from None


@router.post("/jobs/{job_id}/bookmark")
def bookmark(job_id: int, ctx: AgentContext = Depends(get_ctx)):
    j = _owned(ctx, M.Job, job_id)
    j.bookmarked = not j.bookmarked
    return {"bookmarked": j.bookmarked}


@router.post("/jobs/{job_id}/interview-prep")
def interview_prep(job_id: int, ctx: AgentContext = Depends(get_ctx)):
    j = _owned(ctx, M.Job, job_id)
    try:
        return interview.prepare(ctx, j)
    except (AgentError, ledger.LimitExceeded) as e:
        raise HTTPException(400 if isinstance(e, AgentError) else 402, str(e))


# ------------------------------------------------------------------ resumes
@router.post("/jobs/{job_id}/resume", status_code=201)
def tailor_resume(job_id: int, ctx: AgentContext = Depends(get_ctx)):
    j = _owned(ctx, M.Job, job_id)
    try:
        return resume_out(resume_agent.tailor(ctx, j), True)
    except AgentError as e:
        raise _http(e) from None
    except ledger.LimitExceeded as e:
        raise HTTPException(402, str(e))


@router.post("/resumes/base", status_code=201)
def base_resume(ctx: AgentContext = Depends(get_ctx)):
    try:
        return resume_out(resume_agent.tailor(ctx, None), True)
    except AgentError as e:
        raise _http(e) from None


@router.get("/resumes")
def list_resumes(ctx: AgentContext = Depends(get_ctx)):
    rows = ctx.db.scalars(select(M.ResumeVersion).where(M.ResumeVersion.user_id == ctx.user.id).order_by(M.ResumeVersion.id.desc())).all()
    return [resume_out(r) for r in rows]


@router.get("/resumes/{rid}")
def get_resume(rid: int, ctx: AgentContext = Depends(get_ctx)):
    return resume_out(_owned(ctx, M.ResumeVersion, rid), True)


@router.post("/resumes/{rid}/approve")
def approve_resume(rid: int, ctx: AgentContext = Depends(get_ctx)):
    r = _owned(ctx, M.ResumeVersion, rid)
    r.approved = True
    ledger.audit(ctx.db, ctx.user.id, "resume_approved", resume_id=rid)
    return resume_out(r)


@router.get("/resumes/{a}/compare/{b}", response_class=PlainTextResponse)
def compare_resumes(a: int, b: int, ctx: AgentContext = Depends(get_ctx)):
    return resume_agent.diff_versions(_owned(ctx, M.ResumeVersion, a), _owned(ctx, M.ResumeVersion, b)) or "(identical)"


# ------------------------------------------------------------------ applications
@router.post("/jobs/{job_id}/prepare", status_code=201)
def prepare_application(job_id: int, ctx: AgentContext = Depends(get_ctx)):
    j = _owned(ctx, M.Job, job_id)
    try:
        return app_out(app_agent.prepare(ctx, j), j)
    except AgentError as e:
        raise _http(e) from None
    except ledger.LimitExceeded as e:
        raise HTTPException(402, str(e))


@router.get("/applications")
def list_applications(status: str | None = None, ctx: AgentContext = Depends(get_ctx)):
    q = select(M.Application).where(M.Application.user_id == ctx.user.id).order_by(M.Application.id.desc())
    if status:
        q = q.where(M.Application.status == status)
    return [app_out(a, ctx.db.get(M.Job, a.job_id)) for a in ctx.db.scalars(q).all()]


def _csv_safe(value) -> str:
    """Spreadsheet formula injection: job titles/companies come from untrusted sources, so a cell like
    '=HYPERLINK(...)' must never be interpreted as a formula when the CSV is opened in Excel/Sheets."""
    t = str(value)
    return "'" + t if t[:1] in ("=", "+", "-", "@", "\t", "\r") else t


@router.get("/applications/export", response_class=PlainTextResponse)
def export_applications(ctx: AgentContext = Depends(get_ctx)):
    import csv, io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "company", "title", "status", "confirmation", "follow_up", "notes"])
    for a in ctx.db.scalars(select(M.Application).where(M.Application.user_id == ctx.user.id)).all():
        j = ctx.db.get(M.Job, a.job_id)
        w.writerow([_csv_safe(x) for x in (a.id, j.company, j.title, a.status, a.confirmation_ref, a.follow_up_date, a.notes)])
    return PlainTextResponse(buf.getvalue(), media_type="text/csv")


def _app(ctx, app_id) -> M.Application:
    try:
        return app_agent.get_app(ctx, app_id)
    except AgentError as e:
        raise _http(e) from None


def _guard(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except AgentError as e:
        raise _http(e) from None


@router.get("/applications/{app_id}")
def get_application(app_id: int, ctx: AgentContext = Depends(get_ctx)):
    a = _app(ctx, app_id)
    return app_out(a, ctx.db.get(M.Job, a.job_id))


@router.put("/applications/{app_id}/answers")
def put_answers(app_id: int, body: S.AnswersIn, ctx: AgentContext = Depends(get_ctx)):
    return app_out(_guard(app_agent.provide_answers, ctx, _app(ctx, app_id), body.answers, body.remember))


@router.put("/applications/{app_id}/cover-letter")
def put_cover_letter(app_id: int, body: S.CoverLetterIn, ctx: AgentContext = Depends(get_ctx)):
    return app_out(_guard(app_agent.edit_cover_letter, ctx, _app(ctx, app_id), body.text))


@router.post("/applications/{app_id}/approve")
def approve_application(app_id: int, ctx: AgentContext = Depends(get_ctx)):
    return app_out(_guard(app_agent.approve, ctx, _app(ctx, app_id)))


AUTOMATION_SITES = {"greenhouse": "Greenhouse", "lever": "Lever", "ashby": "Ashby", "workable": "Workable"}
MODES = ("off", "assist", "auto")


def _automation(ctx: AgentContext) -> dict:
    row = ctx.db.scalar(select(M.UserSetting).where(M.UserSetting.user_id == ctx.user.id, M.UserSetting.key == "automation"))
    saved = row.value if row else {}
    return {site: (saved.get(site) if saved.get(site) in MODES else "assist") for site in AUTOMATION_SITES}


@router.get("/connectors")
def list_connectors(request: Request, ctx: AgentContext = Depends(get_ctx)):
    conns = request.app.state.connectors
    modes = _automation(ctx)
    return {"connectors": [{"name": n, "available": True} for n in conns],
            "browser_available": "browser" in conns,
            "install_hint": None if "browser" in conns else "pip install playwright && python -m playwright install chromium",
            "headless_server": request.app.state.settings.browser_headless,
            "sites": [{"id": k, "label": v, "mode": modes[k]} for k, v in AUTOMATION_SITES.items()]}


@router.put("/settings/automation")
def put_automation(body: S.AutomationIn, request: Request, ctx: AgentContext = Depends(get_ctx)):
    """Per-site automation: off | assist (fill, you click Submit) | auto (agent submits; needs explicit acknowledgement)."""
    bad = [k for k in body.modes if k not in AUTOMATION_SITES]
    if bad or any(v not in MODES for v in body.modes.values()):
        raise HTTPException(400, f"Sites: {', '.join(AUTOMATION_SITES)}; modes: {', '.join(MODES)}")
    if "auto" in body.modes.values():
        if "browser" not in request.app.state.connectors:
            raise HTTPException(400, "Browser automation isn't installed on this server.")
        if not body.acknowledge_terms:
            raise HTTPException(400, "Auto mode submits applications on your behalf. Set acknowledge_terms=true to confirm you've read the target site's terms and accept responsibility for its use.")
    cur = _automation(ctx)
    cur.update(body.modes)
    row = ctx.db.scalar(select(M.UserSetting).where(M.UserSetting.user_id == ctx.user.id, M.UserSetting.key == "automation"))
    if row is None:
        row = M.UserSetting(user_id=ctx.user.id, key="automation", value=cur)
        ctx.db.add(row)
    row.value = dict(cur)
    ledger.audit(ctx.db, ctx.user.id, "automation_settings_changed", modes=body.modes, acknowledged=body.acknowledge_terms)
    return {"automation": cur}


def _pick_connector(request: Request, ctx: AgentContext, job: M.Job, name: str):
    """Resolve ('auto' | 'manual' | 'browser' | custom) + the user's per-site setting to (connector, mode)."""
    conns = request.app.state.connectors
    if name in ("auto", "browser"):
        b = conns.get("browser")
        ats = b.supports(job.url) if b else None
        if name == "browser" and b is None:
            raise HTTPException(400, "Browser connector isn't installed. pip install playwright && python -m playwright install chromium")
        if b and ats:
            mode = _automation(ctx).get(ats, "assist")
            if mode == "off":
                if name == "browser":
                    raise HTTPException(400, f"Automation is turned off for {ats} in your settings.")
                return conns["manual"], "assist"
            return b, mode
        if name == "browser":
            return b, "assist"   # lets the connector explain why this site isn't supported
        return conns["manual"], "assist"
    conn = conns.get(name)
    if conn is None:
        raise HTTPException(400, f"Unknown connector '{name}'. Available: {', '.join(conns)}")
    return conn, "assist"


@router.post("/applications/{app_id}/submit")
def submit_application(app_id: int, request: Request, connector: str = "auto", ctx: AgentContext = Depends(get_ctx)):
    a = _app(ctx, app_id)
    conn, mode = _pick_connector(request, ctx, ctx.db.get(M.Job, a.job_id), connector)
    return app_out(_guard(app_agent.submit, ctx, a, conn, mode))


@router.post("/applications/{app_id}/verify")
def verify_application(app_id: int, request: Request, connector: str = "browser", ctx: AgentContext = Depends(get_ctx)):
    conn = request.app.state.connectors.get(connector)
    if conn is None:
        raise HTTPException(400, f"Unknown connector '{connector}'")
    return app_out(_guard(app_agent.verify, ctx, _app(ctx, app_id), conn))


@router.post("/applications/{app_id}/confirm")
def confirm_application(app_id: int, body: S.ConfirmIn, ctx: AgentContext = Depends(get_ctx)):
    return app_out(_guard(app_agent.confirm_submitted, ctx, _app(ctx, app_id), body.reference))


@router.post("/applications/{app_id}/cancel")
def cancel_application(app_id: int, ctx: AgentContext = Depends(get_ctx)):
    return app_out(_guard(app_agent.cancel, ctx, _app(ctx, app_id)))


@router.put("/applications/{app_id}/status")
def set_status(app_id: int, body: S.StatusIn, ctx: AgentContext = Depends(get_ctx)):
    return app_out(_guard(tracker.update_status, ctx, _app(ctx, app_id), body.status))


@router.patch("/applications/{app_id}/notes")
def set_notes(app_id: int, body: S.NotesIn, ctx: AgentContext = Depends(get_ctx)):
    a = _app(ctx, app_id)
    try:
        tracker.set_notes(a, body.notes, body.follow_up_date)
    except ValueError:
        raise HTTPException(400, "follow_up_date must be YYYY-MM-DD")
    return app_out(a)


@router.get("/analytics")
def get_analytics(ctx: AgentContext = Depends(get_ctx)):
    return tracker.analytics(ctx)


# ------------------------------------------------------------------ workflows (background agents)
def _run_in_background(app, user_id: int, run_id: int) -> None:
    db = app.state.session_factory()
    try:
        user = db.get(M.User, user_id)
        s = app.state
        orchestrator.run_workflow(AgentContext(db, user, s.llm, s.settings, s.sources), run_id)
    finally:
        db.close()


def _schedule(request: Request, bg: BackgroundTasks, ctx: AgentContext, run: M.WorkflowRun) -> None:
    """Background where the process lives on; inline on serverless, where it would be frozen after responding."""
    if request.app.state.settings.serverless:
        _run_in_background(request.app, ctx.user.id, run.id)
        ctx.db.refresh(run)
    else:
        bg.add_task(_run_in_background, request.app, ctx.user.id, run.id)


def _run_out(r: M.WorkflowRun) -> dict:
    return {"id": r.id, "kind": r.kind, "status": r.status, "params": r.params, "steps": r.steps, "state": r.state, "error": r.error, "updated_at": r.updated_at}


@router.post("/workflows", status_code=202)
def start_workflow(body: S.WorkflowIn, request: Request, bg: BackgroundTasks, ctx: AgentContext = Depends(get_ctx)):
    try:
        ctx.profile()
    except AgentError as e:
        raise _http(e) from None
    run = orchestrator.create_run(ctx, body.model_dump())
    ctx.db.commit()  # the background task opens its own session
    _schedule(request, bg, ctx, run)
    return _run_out(run)


@router.get("/workflows")
def list_workflows(ctx: AgentContext = Depends(get_ctx)):
    return [_run_out(r) for r in ctx.db.scalars(select(M.WorkflowRun).where(M.WorkflowRun.user_id == ctx.user.id).order_by(M.WorkflowRun.id.desc()).limit(20)).all()]


@router.get("/workflows/{rid}")
def get_workflow(rid: int, ctx: AgentContext = Depends(get_ctx)):
    return _run_out(_owned(ctx, M.WorkflowRun, rid))


@router.post("/workflows/{rid}/cancel")
def cancel_workflow(rid: int, ctx: AgentContext = Depends(get_ctx)):
    r = _owned(ctx, M.WorkflowRun, rid)
    if r.status in ("completed", "cancelled"):
        raise HTTPException(409, f"Run already {r.status}")
    r.cancel_requested = True
    if r.status in ("queued", "failed"):
        r.status = "cancelled"
    return _run_out(r)


@router.post("/workflows/{rid}/resume", status_code=202)
def resume_workflow(rid: int, request: Request, bg: BackgroundTasks, ctx: AgentContext = Depends(get_ctx)):
    r = _owned(ctx, M.WorkflowRun, rid)
    if r.status not in ("failed", "queued", "cancelled"):
        raise HTTPException(409, f"Run is {r.status}")
    r.status = "queued"
    r.cancel_requested = False
    ctx.db.commit()
    _schedule(request, bg, ctx, r)
    return _run_out(r)


# ------------------------------------------------------------------ differentiators
def _job_profile_pair(ctx: AgentContext, job_id: int):
    j = _owned(ctx, M.Job, job_id)
    try:
        return j, ctx.profile_dict()
    except AgentError as e:
        raise _http(e) from None


@router.get("/jobs/{job_id}/evidence")
def job_evidence(job_id: int, ctx: AgentContext = Depends(get_ctx)):
    """Proof Map: which real experience backs each skill this job asks for."""
    j, p = _job_profile_pair(ctx, job_id)
    return build_evidence(p, {"required_skills": j.required_skills, "preferred_skills": j.preferred_skills})


@router.get("/jobs/{job_id}/trust")
def job_trust(job_id: int, ctx: AgentContext = Depends(get_ctx)):
    j = _owned(ctx, M.Job, job_id)
    return trust_score({"description": j.description, "company": j.company, "salary_min": j.salary_min, "posted_at": j.posted_at,
                        "required_skills": j.required_skills, "preferred_skills": j.preferred_skills})


@router.post("/jobs/{job_id}/interview-feedback")
def interview_feedback(job_id: int, body: S.FeedbackIn, ctx: AgentContext = Depends(get_ctx)):
    j, p = _job_profile_pair(ctx, job_id)
    ledger.audit(ctx.db, ctx.user.id, "mock_interview_answer_graded", job_id=j.id)
    return grade_answer(body.question, body.answer, p, j.required_skills + j.preferred_skills)


@router.get("/insights/skill-impact")
def insights_skill_impact(min_score: float = 0, ctx: AgentContext = Depends(get_ctx)):
    """What-if: how much would learning each missing skill raise your scores across your jobs?"""
    try:
        p = ctx.profile_dict()
    except AgentError:
        return {"jobs_considered": 0, "skills": []}      # no profile yet: nothing to simulate (not an error)
    jobs = [analysis.job_dict(j) for j in ctx.db.scalars(select(M.Job).where(M.Job.user_id == ctx.user.id)).all()]
    return {"jobs_considered": len(jobs), "skills": skill_impact(p, jobs)}


@router.post("/applications/{app_id}/draft")
def draft_message(app_id: int, body: S.DraftIn, ctx: AgentContext = Depends(get_ctx)):
    return _guard(outreach.draft, ctx, _app(ctx, app_id), body.kind)


@router.post("/searches", status_code=201)
def create_search(body: S.SavedSearchIn, ctx: AgentContext = Depends(get_ctx)):
    s = M.SavedSearch(user_id=ctx.user.id, **body.model_dump())
    ctx.db.add(s)
    ctx.db.flush()
    return _search_out(s)


def _search_out(s: M.SavedSearch) -> dict:
    return {"id": s.id, "name": s.name, "query": s.query, "location": s.location, "remote": s.remote, "last_run": s.last_run, "last_new": s.last_new}


@router.get("/searches")
def list_searches(ctx: AgentContext = Depends(get_ctx)):
    return [_search_out(s) for s in ctx.db.scalars(select(M.SavedSearch).where(M.SavedSearch.user_id == ctx.user.id)).all()]


@router.post("/searches/run-all")
def run_all_searches(ctx: AgentContext = Depends(get_ctx)):
    return {"results": search_agent.run_all(ctx)}


@router.post("/searches/{sid}/run")
def run_one_search(sid: int, ctx: AgentContext = Depends(get_ctx)):
    s = _owned(ctx, M.SavedSearch, sid)
    return _guard(search_agent.run_search, ctx, s)


@router.delete("/searches/{sid}", status_code=204)
def delete_search(sid: int, ctx: AgentContext = Depends(get_ctx)):
    ctx.db.delete(_owned(ctx, M.SavedSearch, sid))
