"""Application agent: prepare -> (human) approve -> submit/verify. Never marks 'submitted' without confirmation."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

from ..models import Application, Job, ResumeVersion
from ..services import ledger
from ..services.prefs import get_prefs
from . import cover_letter as cl
from . import resume as resume_agent
from .analysis import analyze_job, latest_match
from .base import AgentContext, AgentError

TERMINAL = {"rejected", "withdrawn", "cancelled"}


@dataclass
class SubmissionResult:
    confirmed: bool                 # True only with reliable proof (e.g. a confirmation id from the employer system)
    reference: str = ""
    message: str = ""


class ManualInterruption(Exception):
    """CAPTCHA / login / unsupported form. The agent stops; the user finishes manually (we never bypass)."""


class Connector(Protocol):
    name: str

    def submit(self, job: Job, payload: dict) -> SubmissionResult: ...

    # optional: connectors that keep a page open (assist mode) can also implement
    #   verify(job, key) -> SubmissionResult     to look for the employer's confirmation


class ManualConnector:
    """Default connector: assembles the package and tells the user how to finish. Never claims success."""
    name = "manual"

    def submit(self, job: Job, payload: dict) -> SubmissionResult:
        return SubmissionResult(False, "", f"Package ready. Open {job.url or 'the employer site'}, apply with the approved resume and answers, then click 'I submitted it' and paste the confirmation.")


def _log(app: Application, event: str, **detail) -> None:
    app.timeline = [*app.timeline, {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "event": event, **detail}]


def get_app(ctx: AgentContext, app_id: int) -> Application:
    app = ctx.db.get(Application, app_id)
    if app is None or app.user_id != ctx.user.id:  # same response for 'missing' and 'not yours'
        raise AgentError("Application not found")
    return app


def prepare(ctx: AgentContext, job: Job) -> Application:
    existing = ctx.db.query(Application).filter_by(user_id=ctx.user.id, job_id=job.id).one_or_none()
    if existing and existing.status != "cancelled":
        raise DuplicateApplication(f"You already have an application for this job (status: {existing.status}).")
    ledger.check_limit(ctx.db, ctx.user, "applications_prepared")
    ledger.check_limit(ctx.db, ctx.user, "daily_applications")       # plan cap per day
    prefs = get_prefs(ctx.db, ctx.user.id)
    if ledger.applications_today(ctx.db, ctx.user) >= prefs["daily_limit"]:   # the user's own, stricter, cap
        raise ledger.LimitExceeded(f"Daily application limit reached ({prefs['daily_limit']}/day, set in your application preferences).")
    ctx.profile()
    if latest_match(ctx, job.id) is None:
        analyze_job(ctx, job)
    rv = resume_agent.tailor(ctx, job)
    letter = cl.cover_letter(ctx, job)
    answers, missing = cl.draft_answers(ctx, job)
    app = existing or Application(user_id=ctx.user.id, job_id=job.id)
    app.resume_version_id, app.cover_letter, app.answers, app.missing_info = rv.id, letter, answers, missing
    app.status = "needs_info" if missing else "awaiting_approval"
    app.timeline = []
    _log(app, "prepared", missing=[m["key"] for m in missing])
    ctx.db.add(app)
    ctx.db.flush()
    ctx.audit("application", "application_prepared", application_id=app.id, job_id=job.id, status=app.status)
    return app


class DuplicateApplication(AgentError):
    pass


def provide_answers(ctx: AgentContext, app: Application, values: dict[str, str], remember: bool = True) -> Application:
    if app.status in TERMINAL | {"submitted"}:
        raise AgentError(f"Cannot edit an application in status '{app.status}'.")
    answers = dict(app.answers)
    for k, v in values.items():
        q = cl.QUESTIONS.get(k, (k, False))[0]
        answers[k] = {"question": q, "answer": v, "source": "you", "needs_review": False}
    app.answers = answers
    app.missing_info = [m for m in app.missing_info if m["key"] not in values]
    if remember:
        prof = ctx.profile()
        prof.answers = {**(prof.answers or {}), **values}
    if app.status in ("needs_info", "awaiting_approval", "approved"):
        app.status = "needs_info" if app.missing_info else "awaiting_approval"  # edits require re-approval
    _log(app, "answers_updated", keys=list(values))
    ctx.audit("application", "answers_provided", application_id=app.id, keys=list(values))
    return app


def edit_cover_letter(ctx: AgentContext, app: Application, text: str) -> Application:
    if app.status in TERMINAL | {"submitted"}:
        raise AgentError(f"Cannot edit an application in status '{app.status}'.")
    from ..services.truth_guard import validate_generated
    from ..services.experience import total_years
    p = ctx.profile_dict()
    warn = validate_generated(text, p, total_years(p["experience"]))
    app.cover_letter = text
    if app.status == "approved":
        app.status = "awaiting_approval"
    _log(app, "cover_letter_edited", warnings=warn)
    return app


def approve(ctx: AgentContext, app: Application) -> Application:
    """The human checkpoint. Nothing is submitted unless it passes through here."""
    if app.status == "needs_info":
        raise AgentError("Provide the missing answers before approving: " + ", ".join(m["key"] for m in app.missing_info))
    if app.status != "awaiting_approval":
        raise AgentError(f"Only applications awaiting approval can be approved (status: {app.status}).")
    if app.resume_version_id:
        ctx.db.get(ResumeVersion, app.resume_version_id).approved = True
    app.status = "approved"
    _log(app, "approved_by_user")
    ledger.audit(ctx.db, ctx.user.id, "application_approved", actor="user", application_id=app.id)
    return app


def submit(ctx: AgentContext, app: Application, connector: Connector, mode: str = "assist") -> Application:
    if app.status not in ("approved", "failed"):
        raise AgentError(f"Applications must be approved before submission (status: {app.status}).")
    job = ctx.db.get(Job, app.job_id)
    rv = ctx.db.get(ResumeVersion, app.resume_version_id)
    prof = ctx.profile_dict()
    payload = {"resume": rv.content, "resume_text": rv.text, "cover_letter": app.cover_letter,
               "answers": {k: v["answer"] for k, v in app.answers.items()},
               "contact": {"name": rv.content.get("name", ""), "email": rv.content.get("email", ""), "phone": rv.content.get("phone", "")},
               "extras": {k: v for k, v in (prof.get("answers") or {}).items() if k in ("linkedin", "website", "city")},
               "mode": mode, "application_id": app.id}
    try:
        res = connector.submit(job, payload)
    except ManualInterruption as exc:
        app.status = "needs_manual"
        _log(app, "manual_step_required", reason=str(exc))
        ledger.notify(ctx.db, ctx.user.id, "automation_stopped", f"{job.title} at {job.company}: {exc}")
        return app
    except Exception as exc:  # recoverable failure -> user can retry
        app.status = "failed"
        _log(app, "submission_failed", error=str(exc))
        ledger.notify(ctx.db, ctx.user.id, "automation_failed", f"Submission failed for {job.title} at {job.company}: {exc}")
        ctx.audit("application", "submission_failed", application_id=app.id, error=str(exc))
        return app
    if res.confirmed and res.reference:
        app.status, app.confirmation_ref = "submitted", res.reference
        _log(app, "submitted", reference=res.reference, via=connector.name)
    else:
        app.status = "needs_verification"
        _log(app, "needs_verification", message=res.message, via=connector.name, mode=mode)
    ctx.audit("application", "submission_attempted", application_id=app.id, status=app.status, connector=connector.name)
    return app


def verify(ctx: AgentContext, app: Application, connector: Connector) -> Application:
    """Ask the connector whether the employer's confirmation is now visible (assist mode)."""
    if app.status not in ("needs_verification", "needs_manual"):
        raise AgentError(f"Nothing to verify for an application in status '{app.status}'.")
    if not hasattr(connector, "verify"):
        raise AgentError("This connector can't verify; use 'I submitted it' once you have the employer's confirmation.")
    job = ctx.db.get(Job, app.job_id)
    res = connector.verify(job, app.id)
    if res.confirmed and res.reference:
        app.status, app.confirmation_ref = "submitted", res.reference
        _log(app, "submitted", reference=res.reference, via=f"{connector.name}:verified")
        ctx.audit("application", "submission_verified", application_id=app.id, connector=connector.name)
    else:
        _log(app, "verify_pending", message=res.message)
    return app


def confirm_submitted(ctx: AgentContext, app: Application, reference: str) -> Application:
    """User attests they submitted it (and ideally pastes the employer's confirmation)."""
    if app.status not in ("needs_verification", "needs_manual", "approved"):
        raise AgentError(f"Cannot confirm an application in status '{app.status}'.")
    app.status, app.confirmation_ref = "submitted", reference or "user-confirmed"
    _log(app, "submitted", reference=app.confirmation_ref, via="user_confirmation")
    ledger.audit(ctx.db, ctx.user.id, "user_confirmed_submission", actor="user", application_id=app.id)
    return app


def cancel(ctx: AgentContext, app: Application) -> Application:
    if app.status in ("submitted", "interview", "offer", "rejected", "withdrawn"):
        raise AgentError("Already submitted - use withdraw/status updates instead.")
    app.status = "cancelled"
    _log(app, "cancelled_by_user")
    return app
