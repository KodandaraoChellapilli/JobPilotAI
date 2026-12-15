"""Saved searches: re-run a search on demand (or on a schedule) and surface only NEW matches."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from ..models import SavedSearch
from ..services import ledger
from . import analysis, discovery
from .base import AgentContext, AgentError


def run_search(ctx: AgentContext, s: SavedSearch) -> dict:
    res = discovery.discover(ctx, s.query, s.location, s.remote)
    scored = [(j, analysis.analyze_job(ctx, j)) for j in res["new"]]
    s.last_run, s.last_new = datetime.now(timezone.utc), len(res["new"])
    best = max(scored, key=lambda t: t[1].score, default=None)
    if res["new"]:
        ledger.notify(ctx.db, ctx.user.id, "new_jobs", f"Saved search '{s.name}': {len(res['new'])} new job(s)"
                      + (f", best match {best[0].title} at {best[0].company} ({best[1].score:.0f}%)" if best else ""))
    return {"search_id": s.id, "new": len(res["new"]), "duplicates": res["duplicates"], "errors": res["errors"]}


def run_all(ctx: AgentContext) -> list[dict]:
    try:
        ctx.profile()
    except AgentError:
        return []  # nothing to score against yet
    searches = ctx.db.scalars(select(SavedSearch).where(SavedSearch.user_id == ctx.user.id)).all()
    return [run_search(ctx, s) for s in searches]
