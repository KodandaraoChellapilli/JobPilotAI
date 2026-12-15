"""Per-user application preferences (stored in UserSetting key 'apply_prefs')."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import UserSetting

DEFAULTS = {"min_score": 60, "daily_limit": 5, "max_per_run": 3, "auto_prepare": False}
KEY = "apply_prefs"


def get_prefs(db: Session, user_id: int) -> dict:
    row = db.scalar(select(UserSetting).where(UserSetting.user_id == user_id, UserSetting.key == KEY))
    return {**DEFAULTS, **(row.value if row else {})}


def set_prefs(db: Session, user_id: int, **values) -> dict:
    row = db.scalar(select(UserSetting).where(UserSetting.user_id == user_id, UserSetting.key == KEY))
    merged = {**get_prefs(db, user_id), **values}
    if row is None:
        db.add(UserSetting(user_id=user_id, key=KEY, value=merged))
    else:
        row.value = merged
    return merged
