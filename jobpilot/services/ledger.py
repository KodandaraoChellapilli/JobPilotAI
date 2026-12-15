"""Audit log, usage accounting, plan limits and notifications."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import PLANS
from ..models import Application, AuditLog, Notification, UsageRecord, User


class LimitExceeded(Exception):
    pass


def audit(db: Session, user_id: int, action: str, actor: str = "user", **detail) -> None:
    db.add(AuditLog(user_id=user_id, actor=actor, action=action, detail=detail))


def notify(db: Session, user_id: int, kind: str, message: str) -> None:
    db.add(Notification(user_id=user_id, kind=kind, message=message))


def _month_start() -> datetime:
    n = datetime.now(timezone.utc)
    return n.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def usage_summary(db: Session, user: User) -> dict:
    ms = _month_start()
    calls, tin, tout = db.execute(
        select(func.count(UsageRecord.id), func.coalesce(func.sum(UsageRecord.tokens_in), 0), func.coalesce(func.sum(UsageRecord.tokens_out), 0))
        .where(UsageRecord.user_id == user.id, UsageRecord.created_at >= ms)
    ).one()
    prepared = db.scalar(select(func.count(Application.id)).where(Application.user_id == user.id, Application.created_at >= ms)) or 0
    limits = PLANS.get(user.plan, PLANS["free"])
    return {
        "plan": user.plan, "limits": limits,
        "used": {"llm_calls": calls, "applications_prepared": prepared},
        "tokens_in": tin, "tokens_out": tout,
    }


def check_limit(db: Session, user: User, metric: str) -> None:
    u = usage_summary(db, user)
    if u["used"][metric] >= u["limits"][metric]:
        raise LimitExceeded(f"Your '{user.plan}' plan allows {u['limits'][metric]} {metric.replace('_', ' ')} per month.")
