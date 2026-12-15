"""Interview agent: job- and resume-specific preparation. Company facts are NOT fabricated."""
from __future__ import annotations

from ..models import Job
from ..services.experience import total_years
from .analysis import latest_match
from .base import AgentContext

STAR = {"Situation": "Set the scene in one or two sentences.", "Task": "What were you responsible for?",
        "Action": "What did *you* do - specific steps, tools, decisions.", "Result": "Quantify the outcome if you truthfully can."}


def prepare(ctx: AgentContext, job: Job) -> dict:
    p = ctx.profile_dict()
    m = latest_match(ctx, job.id)
    missing = (m.detail.get("missing_required", []) + m.detail.get("missing_preferred", [])) if m else []
    facts = {"job_title": job.title, "company": job.company, "required_skills": job.required_skills, "missing_skills": missing}
    res = ctx.generate("interview", "interview_questions", facts)
    if res is None:
        from ..llm import HeuristicProvider
        res = HeuristicProvider().generate("interview_questions", facts)
    grouped: dict[str, list[str]] = {}
    for line in res.text.splitlines():
        if "|" in line:
            cat, q = line.split("|", 1)
            grouped.setdefault(cat.strip().lower(), []).append(q.strip())
    resume_q = [f"Walk me through this item from your resume: \"{b}\" - what was your specific contribution?"
                for e in p["experience"][:2] for b in e.get("bullets", [])[:2]]
    plan = [{"day": i + 1, "focus": s, "task": f"Review fundamentals of {s}, then build or revisit a small example you can discuss."}
            for i, s in enumerate(missing[:5])]
    if job.min_years and total_years(p["experience"]) < job.min_years:
        plan.append({"day": len(plan) + 1, "focus": "Experience gap", "task": "Prepare 2 stories showing depth and ownership despite fewer years on paper."})
    ctx.audit("interview", "interview_prep_generated", job_id=job.id)
    return {
        "job": {"id": job.id, "title": job.title, "company": job.company},
        "questions": grouped, "resume_based_questions": resume_q,
        "star_template": STAR, "study_plan": plan,
        "company_research": f"No verified company data is available offline. Research {job.company}'s product, recent news and engineering blog, and add notes to your application.",
    }
