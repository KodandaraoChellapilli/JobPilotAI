"""Orchestrator: runs the multi-agent pipeline as resumable, cancellable, logged steps.

discover -> analyze -> shortlist -> prepare.  It stops at 'awaiting_approval'; submission is always a human action."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from ..models import Application, Job, Match, WorkflowRun
from ..services import ledger
from . import analysis, application, career, discovery
from .base import AgentContext, AgentError

STEPS = ["discover", "analyze", "shortlist", "prepare"]


class Cancelled(Exception):
    pass


def create_run(ctx: AgentContext, params: dict) -> WorkflowRun:
    run = WorkflowRun(user_id=ctx.user.id, params=params, state={}, status="queued",
                      steps=[{"name": n, "status": "pending"} for n in STEPS])
    ctx.db.add(run)
    ctx.db.flush()
    ledger.audit(ctx.db, ctx.user.id, "workflow_created", actor="system", run_id=run.id, params=params)
    return run


def _check_cancel(ctx: AgentContext, run: WorkflowRun) -> None:
    ctx.db.refresh(run)
    if run.cancel_requested:
        raise Cancelled()


def run_workflow(ctx: AgentContext, run_id: int) -> WorkflowRun:
    """Execute (or resume) a run. Completed steps are skipped, so interrupted runs continue safely."""
    run = ctx.db.get(WorkflowRun, run_id)
    if run is None or run.user_id != ctx.user.id:
        raise AgentError("Workflow not found")
    if run.status in ("completed", "cancelled"):
        return run
    run.status, run.error, run.cancel_requested = "running", "", False
    ctx.db.commit()
    handlers = {"discover": _discover, "analyze": _analyze, "shortlist": _shortlist, "prepare": _prepare, **career.HANDLERS}
    try:
        for i, step in enumerate(list(run.steps)):
            if step["status"] == "done":
                continue
            _check_cancel(ctx, run)
            _set(run, i, status="running", started=_ts())
            ctx.db.commit()
            detail = handlers[step["name"]](ctx, run)
            _set(run, i, status="done", finished=_ts(), detail=detail)
            ctx.db.commit()
        run.status = "completed"
        label = "Career agent" if run.kind == career.KIND else "Job search"
        ledger.notify(ctx.db, ctx.user.id, "workflow_done", f"{label} run #{run.id} finished: {run.state.get('summary', '')}")
    except Cancelled:
        run.status = "cancelled"
        _mark_running_as(run, "cancelled")
    except Exception as exc:  # keep state; user can resume
        ctx.db.rollback()
        run = ctx.db.get(WorkflowRun, run_id)
        run.status, run.error = "failed", str(exc)
        _mark_running_as(run, "failed", str(exc))
        ledger.notify(ctx.db, ctx.user.id, "automation_failed", f"Run #{run.id} failed: {exc}")
    ledger.audit(ctx.db, ctx.user.id, f"workflow_{run.status}", actor="system", run_id=run.id)
    ctx.db.commit()
    return run


def _ts() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _set(run: WorkflowRun, i: int, **kw) -> None:
    steps = [dict(s) for s in run.steps]
    steps[i].update(kw)
    run.steps = steps


def _mark_running_as(run: WorkflowRun, status: str, error: str = "") -> None:
    steps = [dict(s) for s in run.steps]
    for s in steps:
        if s["status"] == "running":
            s["status"] = status
            if error:
                s["error"] = error
    run.steps = steps


def _state(run: WorkflowRun, **kw) -> None:
    run.state = {**run.state, **kw}


def _discover(ctx, run):
    p = run.params
    res = discovery.discover(ctx, p.get("query", ""), p.get("location", ""), p.get("remote"), p.get("sources"))
    # Re-runs must also consider jobs found earlier (e.g. before the profile existed) that were never scored.
    scored = set(ctx.db.scalars(select(Match.job_id).where(Match.user_id == ctx.user.id)))
    terms = [t for t in p.get("query", "").lower().split() if t]
    new_ids = {j.id for j in res["new"]}
    known = [j.id for j in ctx.db.scalars(select(Job).where(Job.user_id == ctx.user.id)).all()
             if j.id not in scored and j.id not in new_ids and (not terms or any(t in f"{j.title} {j.description}".lower() for t in terms))]
    ids = [j.id for j in res["new"]] + known
    _state(run, job_ids=ids, duplicates=res["duplicates"], source_errors=res["errors"])
    return f"{len(res['new'])} new, {len(known)} earlier unscored, {res['duplicates']} duplicates" + (f", errors: {res['errors']}" if res["errors"] else "")


def _analyze(ctx, run):
    scores = {}
    for jid in run.state.get("job_ids", []):
        _check_cancel(ctx, run)
        if jid in {int(k) for k in run.state.get("scores", {})}:
            continue
        scores[jid] = analysis.analyze_job(ctx, ctx.db.get(Job, jid)).score
    _state(run, scores={**{int(k): v for k, v in run.state.get("scores", {}).items()}, **scores})
    return f"scored {len(scores)} jobs"


def _shortlist(ctx, run):
    min_score = run.params.get("min_score", 60)
    cap = run.params.get("max_prepare", 3)
    ranked = sorted(((v, int(k)) for k, v in run.state.get("scores", {}).items() if v >= min_score), reverse=True)[:cap]
    _state(run, shortlist=[j for _, j in ranked])
    return f"{len(ranked)} jobs at or above {min_score}"


def _prepare(ctx, run):
    prepared, skipped = [], []
    for jid in run.state.get("shortlist", []):
        _check_cancel(ctx, run)
        job = ctx.db.get(Job, jid)
        if ctx.db.query(Application).filter_by(user_id=ctx.user.id, job_id=jid).filter(Application.status != "cancelled").first():
            skipped.append(jid)  # duplicate-application prevention
            continue
        try:
            prepared.append(application.prepare(ctx, job).id)
        except ledger.LimitExceeded as exc:
            skipped.append(jid)
            ledger.notify(ctx.db, ctx.user.id, "limit_reached", str(exc))
            break
    _state(run, prepared=prepared, skipped=skipped,
           summary=f"{len(run.state.get('job_ids', []))} new jobs, {len(prepared)} applications ready for your review")
    return f"{len(prepared)} prepared for approval, {len(skipped)} skipped"
