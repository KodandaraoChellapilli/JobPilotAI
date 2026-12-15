"""Optional in-process scheduler for saved searches. Off by default (SAVED_SEARCH_INTERVAL_MINUTES=0).

For multi-process deployments, call POST /api/searches/run-all from cron / a worker instead."""
from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select

from .agents import searches
from .agents.base import AgentContext
from .models import SavedSearch, User

log = logging.getLogger("jobpilot.scheduler")


def run_due_searches(app) -> int:
    """Run every user's saved searches once. Returns number of searches executed."""
    db = app.state.session_factory()
    n = 0
    try:
        for uid in {u for (u,) in db.execute(select(SavedSearch.user_id).distinct())}:
            user = db.get(User, uid)
            ctx = AgentContext(db, user, app.state.llm, app.state.settings, app.state.sources)
            try:
                n += len(searches.run_all(ctx))
                db.commit()
            except Exception:
                db.rollback()
                log.exception("saved search run failed for user %s", uid)
    finally:
        db.close()
    return n


async def loop(app, minutes: int) -> None:
    while True:
        await asyncio.sleep(minutes * 60)
        await asyncio.to_thread(run_due_searches, app)
