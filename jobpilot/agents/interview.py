"""Interview agent: job- and resume-specific preparation. Company facts are NOT fabricated."""
from __future__ import annotations

from ..models import Job
from ..services.experience import total_years
from .analysis import latest_match
from .base import AgentContext, AgentError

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


# ===================================================================== mock interview sessions
import re
from datetime import datetime, timedelta, timezone
from statistics import mean

from sqlalchemy import select

from ..models import Application, InterviewEvent, InterviewSession, Job
from ..services import ledger
from ..services.answer_feedback import _FILLER, _NUMBERS, _STAR, grade_answer
from ..services.skills import extract_skills
from ..services.truth_guard import unsupported_skills

_KIND_CATS = {"technical": {"technical", "gap"}, "behavioral": {"behavioral", "company"}, "mixed": {"technical", "gap", "behavioral", "company"}}


def _generic_questions(p: dict) -> dict[str, list[str]]:
    qs = {"technical": [f"Describe a project where you used {s}. What trade-offs did you make?" for s in p["skills"][:5]],
          "behavioral": ["Tell me about a time you disagreed with a teammate. How did you resolve it? (use STAR)",
                         "Describe a deadline you were at risk of missing. What did you do? (use STAR)",
                         "Tell me about a mistake you made at work and what you changed afterwards. (use STAR)"],
          "company": ["Why are you looking for a new role, and what would make the next one right?"]}
    return qs


def start_session(ctx: AgentContext, kind: str = "mixed", job: Job | None = None, count: int = 6) -> InterviewSession:
    if kind not in _KIND_CATS:
        raise AgentError("kind must be technical, behavioral or mixed")
    p = ctx.profile_dict()
    grouped = prepare(ctx, job)["questions"] if job else _generic_questions(p)
    cats = _KIND_CATS[kind]
    pool = {c: list(qs) for c, qs in grouped.items() if c in cats}
    ordered: list[tuple[str, str]] = []
    while any(pool.values()) and len(ordered) < count:       # round-robin so a mixed session really mixes
        for c in list(pool):
            if pool[c] and len(ordered) < count:
                ordered.append((c, pool[c].pop(0)))
    if not ordered:
        raise AgentError("Not enough information to generate questions - add skills to your profile or pick a job.")
    s = InterviewSession(user_id=ctx.user.id, job_id=job.id if job else None, kind=kind,
                         title=f"{kind.title()} interview" + (f" - {job.title} @ {job.company}" if job else " - general"),
                         turns=[{"question": q, "category": c, "answer": "", "score": None, "feedback": None} for c, q in ordered])
    ctx.db.add(s)
    ctx.db.flush()
    ctx.audit("interview", "interview_session_started", session_id=s.id, kind=kind, questions=len(ordered), job_id=job.id if job else None)
    return s


def answer_turn(ctx: AgentContext, s: InterviewSession, index: int, answer: str) -> dict:
    if not 0 <= index < len(s.turns):
        raise AgentError("That question number is out of range for this session.")
    if not answer.strip():
        raise AgentError("Write an answer first.")
    ledger.check_limit(ctx.db, ctx.user, "mock_interviews")
    job = ctx.db.get(Job, s.job_id) if s.job_id else None
    fb = grade_answer(s.turns[index]["question"], answer, ctx.profile_dict(), (job.required_skills + job.preferred_skills) if job else [])
    turns = [dict(t) for t in s.turns]
    turns[index].update(answer=answer, score=fb["score"], feedback=fb, category=turns[index]["category"])
    s.turns = turns
    scored = [t["score"] for t in turns if t["score"] is not None]
    if len(scored) == len(turns):
        s.status = "completed"
        ctx.audit("interview", "interview_session_completed", session_id=s.id, average=round(mean(scored), 1))
    ctx.audit("interview", "interview_answer_evaluated", session_id=s.id, question=index + 1, score=fb["score"], category=turns[index]["category"])
    return fb


def session_out(s: InterviewSession) -> dict:
    scored = [t["score"] for t in s.turns if t["score"] is not None]
    return {"id": s.id, "kind": s.kind, "title": s.title, "job_id": s.job_id, "status": s.status, "turns": s.turns, "created_at": s.created_at,
            "answered": len(scored), "total": len(s.turns), "average": round(mean(scored), 1) if scored else None}


def analytics(ctx: AgentContext) -> dict:
    """Performance over time, computed only from the user's real graded answers."""
    sessions = ctx.db.scalars(select(InterviewSession).where(InterviewSession.user_id == ctx.user.id).order_by(InterviewSession.id)).all()
    turns = [(s, t) for s in sessions for t in s.turns if t.get("score") is not None]
    if not turns:
        return {"sessions": len(sessions), "answers": 0, "average": None, "by_category": {}, "trend": [], "weakest_area": None,
                "common_improvements": [], "star_coverage": {}, "improvement": None}
    by_cat: dict[str, list[int]] = {}
    for _, t in turns:
        by_cat.setdefault(t["category"], []).append(t["score"])
    trend = [{"session": s.id, "title": s.title, "average": round(mean(t["score"] for t in s.turns if t.get("score") is not None), 1),
              "date": s.created_at.date().isoformat()} for s in sessions if any(t.get("score") is not None for t in s.turns)]
    tips: dict[str, int] = {}
    star = {k: 0 for k in _STAR}
    beh = 0
    for _, t in turns:
        for tip in (t.get("feedback") or {}).get("improvements", []):
            key = re.sub(r"\d+", "N", tip.split(" - ")[0])[:70]
            tips[key] = tips.get(key, 0) + 1
        if t["category"] in ("behavioral", "company"):
            beh += 1
            for k, v in ((t.get("feedback") or {}).get("star") or {}).items():
                star[k] += 1 if v else 0
    cats = {c: round(mean(v), 1) for c, v in by_cat.items()}
    improvement = round(trend[-1]["average"] - trend[0]["average"], 1) if len(trend) >= 2 else None
    return {"sessions": len(sessions), "answers": len(turns), "average": round(mean(t["score"] for _, t in turns), 1), "by_category": cats,
            "trend": trend, "weakest_area": min(cats, key=cats.get), "improvement": improvement,
            "common_improvements": [k for k, _ in sorted(tips.items(), key=lambda kv: -kv[1])[:4]],
            "star_coverage": {k: round(100 * v / beh) for k, v in star.items()} if beh else {}}


# ===================================================================== STAR assistant & live buddy
def star_assist(ctx: AgentContext, question: str, notes: str = "") -> dict:
    """Pull *your own* experience bullets relevant to the question and show which STAR parts your notes still lack."""
    p = ctx.profile_dict()
    qwords = {w for w in re.findall(r"[a-z]{4,}", question.lower())} - {"tell", "about", "time", "when", "describe", "what", "your", "have", "with", "that", "this"}
    cands = []
    for e in p["experience"]:
        for b in e.get("bullets", []):
            overlap = len(qwords & set(re.findall(r"[a-z]{4,}", b.lower()))) + len({s.lower() for s in extract_skills(question)} & {s.lower() for s in extract_skills(b)}) * 2
            cands.append((overlap, b, f"{e.get('title', '')} @ {e.get('company', '')}"))
    cands.sort(key=lambda c: -c[0])
    low = notes.lower()
    have = {k: bool(re.search(pat, low)) for k, pat in _STAR.items()}
    prompts = {"situation": "Where and when was this? Give one or two sentences of context.", "task": "What were you personally responsible for or trying to achieve?",
               "action": "What did YOU do, step by step? Name the tools and decisions.", "result": "What changed because of it? Add a number only if you truly have one."}
    return {"question": question, "your_material": [{"bullet": b, "from": src} for sc, b, src in cands[:3] if sc > 0] or [{"bullet": b, "from": src} for _, b, src in cands[:2]],
            "star": [{"part": k.title(), "covered": have[k], "prompt": prompts[k]} for k in prompts],
            "outline": "Situation -> Task -> Action -> Result (aim for ~2 minutes; spend half on Action).",
            "note": "Material comes from your own profile. Use only what really happened."}


def buddy(ctx: AgentContext, question: str, partial: str, seconds: float = 0) -> dict:
    """Instant, deterministic hints on an answer in progress. Meant to be called as the user types or dictates
    (the web UI feeds it from the browser's speech recognition where available). Not metered: it never calls an LLM."""
    text = partial.strip()
    words = len(text.split())
    low = text.lower()
    hints: list[dict] = []
    behavioral = "star" in question.lower() or any(w in question.lower() for w in ("tell me about a time", "describe a time", "describe a deadline", "mistake"))
    star = {k: bool(re.search(p, low)) for k, p in _STAR.items()}
    if behavioral and words > 25:
        missing = [k for k, v in star.items() if not v]
        if missing:
            hints.append({"level": "tip", "text": f"Cover the missing STAR part(s): {', '.join(missing)}."})
    if words > 25 and not _NUMBERS.search(text):
        hints.append({"level": "tip", "text": "Add a concrete number or outcome - if it is true."})
    f = len(_FILLER.findall(text))
    if f > 1:
        hints.append({"level": "warn", "text": f"{f} filler words so far - pause instead."})
    if words > 220:
        hints.append({"level": "warn", "text": "You're past ~220 words; land the result now."})
    if seconds and words and seconds > 15 and words / (seconds / 60) > 180:
        hints.append({"level": "warn", "text": "Speaking fast - slow down."})
    inv = unsupported_skills(text, ctx.profile_dict()) if text else []
    if inv:
        hints.append({"level": "warn", "text": "Careful: " + ", ".join(inv) + " isn't in your profile - only claim what you can defend."})
    if re.search(r"\bwe\b", low) and not re.search(r"\bi\b", low) and words > 20:
        hints.append({"level": "tip", "text": "Say what *you* did, not just what 'we' did."})
    if words == 0:
        hints.append({"level": "info", "text": "Start with one sentence of context, then your role."})
    return {"words": words, "star": star, "hints": hints, "on_track": not any(h["level"] == "warn" for h in hints)}


# ===================================================================== scheduled interviews & reminders
def _parse_when(s: str) -> datetime:
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        raise AgentError("starts_at must be an ISO date-time, e.g. 2026-12-20T14:00") from None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def schedule(ctx: AgentContext, application_id: int | None, starts_at: str, kind: str = "interview", location: str = "", notes: str = "") -> InterviewEvent:
    when = _parse_when(starts_at)
    if application_id is not None:
        a = ctx.db.get(Application, application_id)
        if a is None or a.user_id != ctx.user.id:
            raise AgentError("Application not found")
        if a.status == "submitted":
            a.status = "interview"      # a scheduled interview means the employer responded
            a.timeline = [*a.timeline, {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "event": "status_interview", "via": "scheduled"}]
    ev = InterviewEvent(user_id=ctx.user.id, application_id=application_id, starts_at=when.isoformat(), kind=kind[:30], location=location[:300], notes=notes[:2000])
    ctx.db.add(ev)
    ctx.db.flush()
    ctx.audit("interview", "interview_scheduled", event_id=ev.id, application_id=application_id, starts_at=when.isoformat(timespec="minutes"), kind=kind)
    return ev


def event_out(ctx: AgentContext, e: InterviewEvent) -> dict:
    a = ctx.db.get(Application, e.application_id) if e.application_id else None
    j = ctx.db.get(Job, a.job_id) if a else None
    start = _parse_when(e.starts_at)
    delta = start - datetime.now(timezone.utc)
    return {"id": e.id, "application_id": e.application_id, "starts_at": e.starts_at, "kind": e.kind, "location": e.location, "notes": e.notes,
            "job": {"title": j.title, "company": j.company} if j else None, "in_hours": round(delta.total_seconds() / 3600, 1), "past": delta.total_seconds() < 0}


def upcoming(ctx: AgentContext, days: int = 60) -> list[dict]:
    now = datetime.now(timezone.utc)
    evs = [e for e in ctx.db.scalars(select(InterviewEvent).where(InterviewEvent.user_id == ctx.user.id)) if now - timedelta(hours=1) <= _parse_when(e.starts_at) <= now + timedelta(days=days)]
    return [event_out(ctx, e) for e in sorted(evs, key=lambda e: _parse_when(e.starts_at))]


def send_due_reminders(ctx: AgentContext, within_hours: int = 48) -> int:
    """Create one in-app notification per interview starting soon (idempotent: marked as reminded)."""
    n, now = 0, datetime.now(timezone.utc)
    for e in ctx.db.scalars(select(InterviewEvent).where(InterviewEvent.user_id == ctx.user.id, InterviewEvent.reminded.is_(False))):
        start = _parse_when(e.starts_at)
        if now <= start <= now + timedelta(hours=within_hours):
            d = event_out(ctx, e)
            who = f" for {d['job']['title']} at {d['job']['company']}" if d["job"] else ""
            ledger.notify(ctx.db, ctx.user.id, "interview_reminder", f"{e.kind.title()}{who} starts in {max(round(d['in_hours']), 0)}h ({start.strftime('%b %d, %H:%M')} UTC). Review your prep!")
            e.reminded = True
            n += 1
    if n:
        ctx.audit("interview", "interview_reminders_sent", count=n)
    return n


def to_ics(ctx: AgentContext, e: InterviewEvent) -> str:
    start = _parse_when(e.starts_at).astimezone(timezone.utc)
    d = event_out(ctx, e)
    title = f"{e.kind.title()}" + (f": {d['job']['title']} @ {d['job']['company']}" if d["job"] else "")
    esc = lambda s: s.replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;").replace("\n", "\\n")
    fmt = lambda x: x.strftime("%Y%m%dT%H%M%SZ")
    return "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//JobPilotAI//EN", "BEGIN:VEVENT", f"UID:jobpilot-{e.id}-{e.user_id}@jobpilotai",
                        f"DTSTAMP:{fmt(datetime.now(timezone.utc))}", f"DTSTART:{fmt(start)}", f"DTEND:{fmt(start + timedelta(hours=1))}", f"SUMMARY:{esc(title)}",
                        f"LOCATION:{esc(e.location)}", f"DESCRIPTION:{esc(e.notes)}", "BEGIN:VALARM", "TRIGGER:-PT30M", "ACTION:DISPLAY", "DESCRIPTION:Interview soon", "END:VALARM",
                        "END:VEVENT", "END:VCALENDAR", ""])
