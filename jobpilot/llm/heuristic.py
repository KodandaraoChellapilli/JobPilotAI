"""Deterministic, offline provider. Keeps the whole product usable (and testable) with no API key."""
from __future__ import annotations

from .base import LLMResult, estimate_tokens


def _join(items: list[str], n: int = 4) -> str:
    items = items[:n]
    return ", ".join(items[:-1]) + f" and {items[-1]}" if len(items) > 1 else (items[0] if items else "")


class HeuristicProvider:
    name = "heuristic"
    model = "heuristic-v1"

    def generate(self, task: str, facts: dict, instructions: str = "") -> LLMResult:
        fn = getattr(self, f"_{task}", None)
        if fn is None:
            raise NotImplementedError(task)
        text = fn(facts)
        return LLMResult(text=text, model=self.model, tokens_in=estimate_tokens(str(facts)), tokens_out=estimate_tokens(text))

    # --- tasks -------------------------------------------------------------------------------
    def _summary(self, f: dict) -> str:
        skills = _join(f.get("matched_skills") or f.get("skills", []), 5)
        years = f.get("years", 0)
        head = f.get("headline") or "Professional"
        exp = f"{years:g}+ years of experience" if years >= 1 else "Early-career experience"
        s = f"{head} with {exp}"
        return s + (f" working with {skills}." if skills else ".")

    def _cover_letter(self, f: dict) -> str:
        matched = _join(f.get("matched_skills", []), 4)
        latest = (f.get("latest_role") or {})
        para2 = ""
        if latest:
            para2 = f"In my most recent role as {latest.get('title')} at {latest.get('company')}, I worked on the kind of problems this role involves."
            if latest.get("top_bullet"):
                para2 += f" For example: {latest['top_bullet'].rstrip('.')}."
        lines = [
            f"Dear {f.get('company', 'Hiring Team')} Hiring Team,",
            "",
            f"I am writing to apply for the {f['job_title']} position at {f['company']}."
            + (f" My background includes {matched}, which lines up with what you are looking for." if matched else ""),
            "",
            para2,
            "" if para2 else None,
            "I would welcome the chance to discuss how my experience can help your team. Thank you for your time and consideration.",
            "",
            f"Sincerely,\n{f.get('name', '')}",
        ]
        return "\n".join(l for l in lines if l is not None).replace("\n\n\n", "\n\n")

    def _short_message(self, f: dict) -> str:
        m = _join(f.get("matched_skills", []), 3)
        return f"Hello, I'm interested in the {f['job_title']} role at {f['company']}." + (f" My experience with {m} is a strong fit." if m else "")

    def _why_company(self, f: dict) -> str:
        m = _join(f.get("matched_skills", []), 3)
        return (f"{f['company']}'s {f['job_title']} role matches my experience" + (f" with {m}" if m else "") + ". [Draft - please add what specifically attracts you to the company.]")

    def _interview_questions(self, f: dict) -> str:
        qs = []
        for s in f.get("required_skills", [])[:6]:
            qs.append(f"technical|Describe a project where you used {s}. What trade-offs did you make?")
        for s in f.get("missing_skills", [])[:3]:
            qs.append(f"gap|The role uses {s}, which isn't in your background. How would you get productive quickly?")
        qs += [
            "behavioral|Tell me about a time you disagreed with a teammate. How did you resolve it? (use STAR)",
            "behavioral|Describe a deadline you were at risk of missing. What did you do? (use STAR)",
            f"company|Why {f.get('company', 'this company')}, and why this role?",
            "ask|What does success look like in the first 90 days?",
            "ask|How does the team handle on-call, code review and technical debt?",
        ]
        return "\n".join(qs)

    def _follow_up_email(self, f: dict) -> str:
        m = _join(f.get("matched_skills", []), 3)
        wait = f" about {f['days_since']} days ago" if f.get("days_since") is not None else " recently"
        return (f"Subject: Following up on my {f['job_title']} application\n\nHello,\n\nI applied for the {f['job_title']} role at {f['company']}{wait} and wanted to reiterate my interest."
                + (f" My experience with {m} fits what the role needs." if m else "") + "\nIs there any update on the hiring timeline, or anything further I can provide?\n\nThank you,\n" + f.get("name", ""))

    def _thank_you_email(self, f: dict) -> str:
        return (f"Subject: Thank you - {f['job_title']} interview\n\nHello,\n\nThank you for taking the time to speak with me about the {f['job_title']} role at {f['company']}. "
                "[Add one specific thing you discussed that you found interesting.] I enjoyed learning more about the team and remain very interested.\n\nBest regards,\n" + f.get("name", ""))

    def _outreach_message(self, f: dict) -> str:
        m = _join(f.get("matched_skills", []), 3)
        return (f"Hi [name], I'm applying for the {f['job_title']} role at {f['company']}." + (f" I've worked with {m} and would value 10 minutes to hear what the team is focused on." if m else " I'd value 10 minutes to hear what the team is focused on.")
                + " Thanks for considering it.")
