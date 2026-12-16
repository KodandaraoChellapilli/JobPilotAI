"""Discovery agent: search sources -> normalise -> de-duplicate -> store jobs."""
from __future__ import annotations

from dataclasses import replace

from ..models import Job
from ..services.dedupe import fingerprint
from ..services.job_analysis import analyze_description
from ..sources import RawJob, SourceError
from .base import AgentContext


def discover(ctx: AgentContext, query: str, location: str = "", remote: bool | None = None,
             source_names: list[str] | None = None, limit: int = 25) -> dict:
    """Returns {'new': [Job], 'duplicates': int, 'errors': [str]}."""
    new: list[Job] = []
    dupes, errors = 0, []
    for src in ctx.sources:
        if source_names and src.name not in source_names:
            continue
        try:
            raws = src.search(query, location, remote, limit)
        except SourceError as exc:  # one flaky source must not break the search
            errors.append(str(exc))
            continue
        for raw in raws:
            job = _store(ctx, raw)
            if job is None:
                dupes += 1
            else:
                new.append(job)
    ctx.audit("discovery", "jobs_discovered", query=query, new=len(new), duplicates=dupes, errors=errors)
    return {"new": new, "duplicates": dupes, "errors": errors}


def _clip(raw: RawJob) -> RawJob:
    """Feeds can exceed column sizes; Postgres rejects those rows, so trim instead of failing the search."""
    limits = {"external_id": 200, "title": 300, "company": 200, "location": 200, "url": 500, "employment_type": 30, "posted_at": 40, "work_mode": 20}
    return replace(raw, **{k: (getattr(raw, k) or "")[:n] for k, n in limits.items()})


def _store(ctx: AgentContext, raw: RawJob) -> Job | None:
    raw = _clip(raw)
    fp = fingerprint(raw.title, raw.company, raw.location)
    existing = ctx.db.query(Job).filter_by(user_id=ctx.user.id, fingerprint=fp).one_or_none()
    if existing:
        if raw.source not in [existing.source, *existing.seen_in]:
            existing.seen_in = [*existing.seen_in, raw.source]
        return None
    a = analyze_description(raw.description)
    sal = a["salary"]
    job = Job(
        user_id=ctx.user.id, source=raw.source, external_id=raw.external_id, fingerprint=fp,
        title=raw.title, company=raw.company, location=raw.location,
        work_mode=raw.work_mode or a["work_mode"],
        salary_min=raw.salary_min or (sal[0] if sal else None), salary_max=raw.salary_max or (sal[1] if sal else None),
        employment_type=raw.employment_type, description=raw.description, url=raw.url, posted_at=raw.posted_at,
        required_skills=a["required_skills"], preferred_skills=a["preferred_skills"], min_years=a["min_years"],
    )
    ctx.db.add(job)
    ctx.db.flush()
    return job


def import_job(ctx: AgentContext, title: str, company: str, description: str, location: str = "", url: str = "") -> Job:
    """User pastes a posting from anywhere (works for sources we can't or shouldn't scrape)."""
    job = _store(ctx, RawJob("manual", "", title, company, description, location, url))
    if job is None:
        job = ctx.db.query(Job).filter_by(user_id=ctx.user.id, fingerprint=fingerprint(title, company, location)).one()
    return job
