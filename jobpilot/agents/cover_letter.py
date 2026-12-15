"""Cover-letter & application-answer agent. Sensitive answers come only from the user, never from a model."""
from __future__ import annotations

from ..llm import HeuristicProvider
from ..models import Job
from ..services.experience import total_years
from ..services.truth_guard import validate_generated
from .base import AgentContext
from .resume import _relevance

QUESTIONS = {
    "work_authorization": ("Are you legally authorized to work in the country of this job?", True),
    "sponsorship": ("Will you now or in the future require visa sponsorship?", True),
    "salary_expectation": ("What are your salary expectations?", True),
    "availability": ("When can you start / what is your notice period?", True),
    "years_experience": ("How many years of professional experience do you have?", False),
    "why_company": ("Why do you want to work here?", False),
}


def _facts(ctx: AgentContext, job: Job, p: dict) -> dict:
    have = {s.lower() for s in p["skills"]}
    matched = [s for s in job.required_skills + job.preferred_skills if s.lower() in have]
    latest = None
    if p["experience"]:
        e = p["experience"][0]
        top = max(e.get("bullets", []) or [""], key=lambda b: _relevance(b, job))
        latest = {"title": e["title"], "company": e["company"], "top_bullet": top}
    return {"name": p["full_name"], "job_title": job.title, "company": job.company, "matched_skills": matched,
            "latest_role": latest, "years": total_years(p["experience"]), "headline": p["headline"]}


def _grounded(ctx: AgentContext, task: str, facts: dict, p: dict, years: float) -> tuple[str, bool]:
    """Returns (text, ai_generated). Falls back to the deterministic provider if output fails the truth guard."""
    res = ctx.generate("cover_letter", task, facts)
    if res:
        problems = validate_generated(res.text, p, years)
        if not problems:
            return res.text.strip(), res.model != HeuristicProvider.model
        ctx.audit("cover_letter", "llm_output_rejected", task=task, problems=problems)
    return HeuristicProvider().generate(task, facts).text, False


def cover_letter(ctx: AgentContext, job: Job) -> str:
    p = ctx.profile_dict()
    return _grounded(ctx, "cover_letter", _facts(ctx, job, p), p, total_years(p["experience"]))[0]


def short_message(ctx: AgentContext, job: Job) -> str:
    p = ctx.profile_dict()
    return _grounded(ctx, "short_message", _facts(ctx, job, p), p, total_years(p["experience"]))[0]


def draft_answers(ctx: AgentContext, job: Job) -> tuple[dict, list[dict]]:
    """Return (answers, missing). Anything that can't be answered truthfully goes to `missing`."""
    p = ctx.profile_dict()
    saved = p.get("answers") or {}
    answers: dict[str, dict] = {}
    missing: list[dict] = []

    def need(key: str, why: str) -> None:
        missing.append({"key": key, "question": QUESTIONS[key][0], "reason": why})

    for key in ("work_authorization", "sponsorship", "salary_expectation", "availability"):
        if key in saved and saved[key] not in ("", None):
            answers[key] = {"question": QUESTIONS[key][0], "answer": saved[key], "source": "approved", "needs_review": False}
    if "work_authorization" not in answers:
        if p["work_authorization"]:
            answers["work_authorization"] = {"question": QUESTIONS["work_authorization"][0], "answer": p["work_authorization"], "source": "profile", "needs_review": False}
        else:
            need("work_authorization", "Legally important - never guessed.")
    if "sponsorship" not in answers:
        if p["requires_sponsorship"] is not None:
            answers["sponsorship"] = {"question": QUESTIONS["sponsorship"][0], "answer": "Yes" if p["requires_sponsorship"] else "No", "source": "profile", "needs_review": False}
        else:
            need("sponsorship", "Legally important - never guessed.")
    if "salary_expectation" not in answers:
        if p["salary_min"]:
            answers["salary_expectation"] = {"question": QUESTIONS["salary_expectation"][0], "answer": f"Minimum {p['salary_min']:,}, open to discussion based on total compensation.", "source": "profile", "needs_review": True}
        else:
            need("salary_expectation", "Set a minimum salary in your profile.")
    if "availability" not in answers:
        need("availability", "Your start date / notice period is not in your profile.")

    yrs = total_years(p["experience"])
    answers["years_experience"] = {"question": QUESTIONS["years_experience"][0], "answer": f"{yrs:g}", "source": "computed from your experience dates", "needs_review": False}
    if "why_company" in saved:
        answers["why_company"] = {"question": QUESTIONS["why_company"][0], "answer": saved["why_company"], "source": "approved", "needs_review": False}
    else:
        text, _ = _grounded(ctx, "why_company", _facts(ctx, job, p), p, yrs)
        answers["why_company"] = {"question": QUESTIONS["why_company"][0], "answer": text, "source": "ai_draft", "needs_review": True}
    return answers, missing
