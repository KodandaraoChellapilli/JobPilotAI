"""Job Trust Score: transparent heuristics for scam, ghost and low-quality postings.

It reports *signals* the user can verify, not accusations. Absence of signals is not proof a job is real."""
from __future__ import annotations

import re
from datetime import datetime, timezone

_PAY_TO_WORK = re.compile(r"registration fee|training fee|pay (?:a |for )?(?:the )?(?:equipment|kit|deposit)|purchase (?:your own )?equipment|send (?:us )?money|wire transfer|gift cards?|processing fee|refundable deposit|cashier'?s? check", re.I)
_OFF_PLATFORM = re.compile(r"telegram|whatsapp|signal app|text us at|wechat|(?:@gmail|@yahoo|@outlook|@hotmail|@aol)\.com", re.I)
_TOO_GOOD = re.compile(r"no (?:experience|skills|resume) (?:needed|required|necessary)|earn \$?\d[\d,]*\s*(?:/|per|a)\s*(?:day|week)|guaranteed (?:income|pay)|be your own boss|unlimited earning", re.I)
_URGENT = re.compile(r"urgent(?:ly)? hiring|immediate start|apply (?:now|today|immediately)|limited (?:spots|openings)|hiring immediately", re.I)
_VAGUE_CO = {"confidential", "stealth", "private", "undisclosed", "unknown", ""}


def trust_score(job: dict) -> dict:
    desc = job.get("description", "") or ""
    signals: list[dict] = []
    score = 100

    def hit(points: int, severity: str, text: str) -> None:
        nonlocal score
        score -= points
        signals.append({"severity": severity, "text": text})

    if _PAY_TO_WORK.search(desc):
        hit(55, "high", "Asks you to pay fees, buy equipment or send money. Legitimate employers don't.")
    if _OFF_PLATFORM.search(desc):
        hit(30, "high", "Directs you to Telegram/WhatsApp or a free personal email instead of a company channel.")
    if _TOO_GOOD.search(desc):
        hit(25, "medium", "'No experience needed' / guaranteed-earnings language is typical of low-quality or fraudulent offers.")
    if (job.get("salary_min") or 0) > 400_000:
        hit(15, "medium", "Salary is unusually high; verify it on the company's own site.")
    if len(desc.strip()) < 200:
        hit(15, "medium", "Very short description - you can't tell what the role actually involves.")
    if _URGENT.search(desc) or desc.count("!") >= 3:
        hit(10, "low", "High-pressure wording (urgent / apply now / many exclamation marks).")
    if (job.get("company", "") or "").strip().lower() in _VAGUE_CO:
        hit(15, "medium", "Employer name is hidden or generic.")
    if not job.get("required_skills") and not job.get("preferred_skills"):
        hit(10, "low", "No concrete skills or tools are named.")
    posted = job.get("posted_at") or ""
    try:
        d = datetime.fromisoformat(posted.replace("Z", "+00:00"))
        age = (datetime.now(timezone.utc) - (d if d.tzinfo else d.replace(tzinfo=timezone.utc))).days
        if age > 60:
            hit(15, "medium", f"Posted {age} days ago - may be stale or a 'ghost' listing.")
    except ValueError:
        pass
    score = max(0, score)
    level = "high" if score >= 80 else "medium" if score >= 50 else "low"
    return {"score": score, "level": level, "signals": signals,
            "advice": {"high": "No red flags detected. Still verify the employer's careers page before sharing personal data.",
                       "medium": "Some warning signs. Confirm the posting on the company's official site before applying.",
                       "low": "Multiple serious warning signs. Do not share personal documents, pay anything, or move to chat apps."}[level]}
