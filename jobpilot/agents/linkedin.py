"""LinkedIn tools. Works on text the user pastes from their own profile (we never scrape LinkedIn).
Suggestions are built from the user's real profile and the real jobs they've collected - never invented."""
from __future__ import annotations

import re
from collections import Counter

from sqlalchemy import select

from ..llm import HeuristicProvider
from ..models import Job
from ..services.experience import total_years
from ..services.skills import extract_skills
from ..services.truth_guard import validate_generated
from .base import AgentContext, AgentError
from .profile import parse_resume_text

_HEADLINE_RE = re.compile(r"^(headline|title)\s*[:\-]\s*(.+)$", re.I | re.M)
_ABOUT_RE = re.compile(r"(?:^|\n)\s*about\s*\n(.+?)(?=\n\s*(?:experience|education|skills|licenses|certifications|projects)\s*\n|\Z)", re.I | re.S)


def _market_skills(ctx: AgentContext) -> Counter:
    c: Counter = Counter()
    for j in ctx.db.scalars(select(Job).where(Job.user_id == ctx.user.id)):
        c.update(j.required_skills + j.preferred_skills)
    return c


def headline_options(profile: dict, market: Counter) -> list[str]:
    """Headline candidates assembled only from facts the user has (their titles and skills)."""
    have = {s.lower(): s for s in profile["skills"]}
    in_demand = [have[s.lower()] for s, _ in market.most_common(20) if s.lower() in have][:3] or profile["skills"][:3]
    title = (profile["target_titles"] or [profile["headline"] or (profile["experience"][0]["title"] if profile["experience"] else "")])[0]
    years = total_years(profile["experience"])
    out = []
    if title and in_demand:
        out.append(f"{title} | {' | '.join(in_demand)}")
    if title and years >= 1:
        out.append(f"{title} with {years:g}+ years of experience" + (f" in {in_demand[0]}" if in_demand else ""))
    if title and profile["experience"] and profile["experience"][0].get("company"):
        out.append(f"{title} at {profile['experience'][0]['company']} | {', '.join(in_demand[:2])}".rstrip(" |,"))
    return list(dict.fromkeys(o for o in out if o))[:3]


def _about_draft(ctx: AgentContext, profile: dict) -> str:
    years = total_years(profile["experience"])
    top = next((b for e in profile["experience"] for b in e.get("bullets", [])), "")
    facts = {"headline": profile["headline"], "years": years, "skills": profile["skills"], "matched_skills": profile["skills"][:6],
             "top_bullet": top, "name": profile["full_name"]}
    res = ctx.generate("linkedin", "summary", facts)
    text = res.text.strip() if res else ""
    if not text or validate_generated(text, profile, years):
        text = HeuristicProvider().generate("summary", facts).text
    if top:
        text += f" Recently: {top.rstrip('.')}."
    return text + " Open to conversations about " + (profile["target_titles"][0] if profile["target_titles"] else "new opportunities") + "."


def analyze(ctx: AgentContext, text: str = "") -> dict:
    p = ctx.profile_dict()
    market = _market_skills(ctx)
    m = _HEADLINE_RE.search(text or "")
    headline = m.group(2).strip() if m else (text.strip().splitlines()[1].strip() if text and len(text.strip().splitlines()) > 1 else p["headline"])
    a = _ABOUT_RE.search(text or "")
    about = a.group(1).strip() if a else (p["summary"] if not text else "")
    listed = {s.lower() for s in extract_skills(text)} if text else {s.lower() for s in p["skills"]}
    findings: list[dict] = []

    def add(area, ok, good, fix, weight):
        findings.append({"area": area, "status": "ok" if ok else "warn", "message": good if ok else fix, "weight": weight})

    add("Headline length", 40 <= len(headline) <= 220, "Headline uses its space well.", "Headline is short or missing - LinkedIn allows 220 characters; use them for role + top skills.", 20)
    targets = [t.lower() for t in p["target_titles"]]
    add("Target role keyword", bool(targets) and any(t.split()[0] in headline.lower() for t in targets if t), "Headline names your target role.",
        "Include your target job title in the headline so recruiters' searches find you.", 20)
    words = len(about.split())
    add("About section", 80 <= words <= 300, f"About section is {words} words - a good length.", f"About section is {words} words; aim for 80-300 and lead with your value.", 20)
    add("First-person voice", not about or bool(re.search(r"\b(I|my|I'm|I've)\b", about)), "About reads naturally in first person.", "Write the About section in first person - it converts better than a third-person bio.", 10)
    top_market = [s for s, _ in market.most_common(10)]
    missing_kw = [s for s in top_market if s.lower() in {x.lower() for x in p["skills"]} and s.lower() not in listed]
    add("In-demand skills listed", not missing_kw, "Your in-demand skills are listed.",
        "Add these skills you already have - they appear in your saved jobs: " + ", ".join(missing_kw[:6]) + ".", 20)
    add("Skills count", len(listed) >= 10, f"{len(listed)} skills listed.", f"Only {len(listed)} skills detected; LinkedIn recommends 10+ (you have {len(p['skills'])} in your profile).", 10)
    score = round(sum(f["weight"] for f in findings if f["status"] == "ok"))
    return {"score": score, "findings": findings, "headline_options": headline_options(p, market), "about_draft": _about_draft(ctx, p),
            "skills_to_add": missing_kw, "market_basis": f"Based on {sum(market.values())} skill mentions across your {len(market)} distinct tracked skills." if market else
            "Search for jobs to get market-based keyword suggestions.", "note": "Drafts use only facts from your profile. Review before pasting into LinkedIn."}


def to_profile(text: str) -> dict:
    """LinkedIn profile text (or its PDF export) -> a DRAFT profile for review. Nothing is saved."""
    if len(text.strip()) < 40:
        raise AgentError("Paste more of your LinkedIn profile (Experience, Skills, Education).")
    t = re.sub(r"^\s*(?:Contact|Top skills|Languages|Page \d+ of \d+)\s*$", "", text, flags=re.I | re.M)
    t = re.sub(r"^\s*(Top Skills)\s*$", "Skills", t, flags=re.I | re.M)
    draft = parse_resume_text(t)
    if not draft["headline"]:
        m = _HEADLINE_RE.search(text)
        draft["headline"] = m.group(2).strip() if m else ""
    draft["warnings"].insert(0, "Converted from LinkedIn text. LinkedIn exports omit contact details and bullets - review every field before saving.")
    return draft
