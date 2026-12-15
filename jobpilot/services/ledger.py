"""Audit log, usage accounting, plan limits and notifications."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import LEGACY_PLANS, PLANS
from ..models import Application, AuditLog, Notification, UsageRecord, User


class LimitExceeded(Exception):
    pass


# Feature metric -> the audit actions that count as one use. Counting audit rows means every metered
# feature is verifiable in the Activity log, and no separate counter can drift out of sync.
FEATURE_ACTIONS = {
    "ats_checks": ("ats_checked",),
    "mock_interviews": ("interview_answer_evaluated", "mock_interview_answer_graded"),
    "career_agent_runs": ("career_agent_started",),
    "exports": ("resume_exported",),
    "linkedin_tools": ("linkedin_analyzed", "linkedin_converted"),
}


def plan_of(user: User) -> str:
    p = LEGACY_PLANS.get(user.plan, user.plan)
    return p if p in PLANS else "free"


def audit(db: Session, user_id: int, action: str, actor: str = "user", **detail) -> None:
    db.add(AuditLog(user_id=user_id, actor=actor, action=action, detail=detail))


def notify(db: Session, user_id: int, kind: str, message: str) -> None:
    db.add(Notification(user_id=user_id, kind=kind, message=message))


def _month_start() -> datetime:
    n = datetime.now(timezone.utc)
    return n.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _day_start() -> datetime:
    return datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)


def applications_today(db: Session, user: User) -> int:
    return db.scalar(select(func.count(Application.id)).where(Application.user_id == user.id, Application.created_at >= _day_start())) or 0


def usage_summary(db: Session, user: User) -> dict:
    ms = _month_start()
    calls, tin, tout = db.execute(
        select(func.count(UsageRecord.id), func.coalesce(func.sum(UsageRecord.tokens_in), 0), func.coalesce(func.sum(UsageRecord.tokens_out), 0))
        .where(UsageRecord.user_id == user.id, UsageRecord.created_at >= ms)
    ).one()
    prepared = db.scalar(select(func.count(Application.id)).where(Application.user_id == user.id, Application.created_at >= ms)) or 0
    used = {"llm_calls": calls, "applications_prepared": prepared, "daily_applications": applications_today(db, user)}
    for metric, actions in FEATURE_ACTIONS.items():
        used[metric] = db.scalar(select(func.count(AuditLog.id)).where(
            AuditLog.user_id == user.id, AuditLog.action.in_(actions), AuditLog.created_at >= ms)) or 0
    plan = plan_of(user)
    return {"plan": plan, "limits": PLANS[plan], "used": used, "tokens_in": tin, "tokens_out": tout}


def check_limit(db: Session, user: User, metric: str) -> None:
    u = usage_summary(db, user)
    if u["used"][metric] >= u["limits"][metric]:
        per = "per day" if metric.startswith("daily_") else "per month"
        raise LimitExceeded(f"Your '{u['plan']}' plan allows {u['limits'][metric]} {metric.replace('daily_', '').replace('_', ' ')} {per}. "
                            "Upgrade in Billing to continue.")
