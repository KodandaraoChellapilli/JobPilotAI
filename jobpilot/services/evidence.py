"""Proof Map: for every skill a job wants, show WHERE in the candidate's real history it is evidenced.

Unlike keyword optimisers, this makes claims auditable: 'proven' (used in a role), 'listed_only' (in the skills
list but never shown in an experience bullet - weak, be ready to discuss it) or 'missing' (don't claim it)."""
from __future__ import annotations

from .experience import years_with_skill
from .skills import extract_skills


def build_evidence(profile: dict, job: dict) -> dict:
    have = {s.lower() for s in profile.get("skills", [])}
    rows = []
    for required, skills in ((True, job.get("required_skills", [])), (False, job.get("preferred_skills", []))):
        for skill in skills:
            proofs = []
            for e in profile.get("experience", []):
                for b in e.get("bullets", []):
                    if skill in extract_skills(b):
                        proofs.append({"role": e.get("title", ""), "company": e.get("company", ""), "bullet": b})
                if not any(p["role"] == e.get("title") for p in proofs) and skill in extract_skills(e.get("title", "")):
                    proofs.append({"role": e.get("title", ""), "company": e.get("company", ""), "bullet": "(in job title)"})
            for pr in profile.get("projects", []):
                if skill in extract_skills(str(pr)):
                    proofs.append({"role": "Project", "company": "", "bullet": str(pr)})
            status = "proven" if proofs else "listed_only" if skill.lower() in have else "missing"
            rows.append({"skill": skill, "required": required, "status": status, "evidence": proofs[:3],
                         "years": years_with_skill(profile.get("experience", []), skill)})
    req = [r for r in rows if r["required"]]
    proven_req = sum(1 for r in req if r["status"] == "proven")
    return {
        "rows": rows,
        "proof_ratio": round(proven_req / len(req), 2) if req else None,
        "summary": (f"{proven_req} of {len(req)} required skills are backed by a real experience bullet."
                    if req else "No required skills detected in this posting."),
        "weak": [r["skill"] for r in rows if r["status"] == "listed_only"],
    }
