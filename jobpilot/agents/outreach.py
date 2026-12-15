"""Outreach agent: follow-up, thank-you and recruiter messages. Same truth guard as every other generated text."""
from __future__ import annotations

from datetime import datetime, timezone

from ..models import Application, Job
from ..services.experience import total_years
from .base import AgentContext, AgentError
from .cover_letter import _facts, _grounded

KINDS = {"follow_up": "follow_up_email", "thank_you": "thank_you_email", "outreach": "outreach_message"}
_NEEDS_SUBMITTED = {"follow_up": {"submitted", "interview", "offer"}, "thank_you": {"interview", "offer"}}


def draft(ctx: AgentContext, app: Application, kind: str) -> dict:
    if kind not in KINDS:
        raise AgentError(f"kind must be one of: {', '.join(KINDS)}")
    allowed = _NEEDS_SUBMITTED.get(kind)
    if allowed and app.status not in allowed:
        raise AgentError(f"A {kind.replace('_', ' ')} only makes sense once the application is {' / '.join(sorted(allowed))} (status: {app.status}).")
    job = ctx.db.get(Job, app.job_id)
    p = ctx.profile_dict()
    facts = _facts(ctx, job, p)
    sub = next((t for t in reversed(app.timeline) if t["event"] == "submitted"), None)
    facts["days_since"] = (datetime.now(timezone.utc) - datetime.fromisoformat(sub["at"])).days if sub else None
    text, ai = _grounded(ctx, KINDS[kind], facts, p, total_years(p["experience"]))
    ctx.audit("outreach", "draft_generated", application_id=app.id, kind=kind)
    return {"kind": kind, "text": text, "ai_generated": ai, "note": "Draft only - review and edit; nothing is sent from JobPilotAI."}
