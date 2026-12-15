"""Explainable candidate-to-job match scoring. Scores are estimates, never hiring predictions."""
from __future__ import annotations

from .experience import total_years

WEIGHTS = {"required": 55, "preferred": 15, "experience": 15, "location": 10, "title": 5}


def _overlap(a: str, b: str) -> bool:
    ta, tb = set(a.lower().split()), set(b.lower().split())
    stop = {"the", "a", "of", "and", "senior", "junior", "sr", "jr", "lead", "staff"}
    return bool((ta - stop) & (tb - stop))


def score_match(profile: dict, job: dict, weights: dict[str, int] | None = None) -> dict:
    w = dict(weights or WEIGHTS)
    have = {s.lower(): s for s in profile.get("skills", [])}
    req, pref = job.get("required_skills", []), job.get("preferred_skills", [])
    matched_req = [s for s in req if s.lower() in have]
    missing_req = [s for s in req if s.lower() not in have]
    matched_pref = [s for s in pref if s.lower() in have]
    missing_pref = [s for s in pref if s.lower() not in have]

    parts: dict[str, float | None] = {}
    parts["required"] = len(matched_req) / len(req) if req else None
    parts["preferred"] = len(matched_pref) / len(pref) if pref else None

    years = total_years(profile.get("experience", []))
    need = job.get("min_years")
    parts["experience"] = min(1.0, years / need) if need else None

    pref_mode, mode, loc = profile.get("remote_preference", "any"), job.get("work_mode", "unknown"), (job.get("location") or "").lower()
    locs = [l.lower() for l in profile.get("locations", [])]
    if pref_mode == "any" and not locs:
        parts["location"] = None
    elif mode == "remote" and pref_mode in ("remote", "any", "hybrid"):
        parts["location"] = 1.0
    elif locs and any(l.split(",")[0] in loc for l in locs):
        parts["location"] = 1.0 if pref_mode in ("any", mode) or mode == "unknown" else 0.6
    elif mode == "unknown" and not locs:
        parts["location"] = None
    else:
        parts["location"] = 0.0

    targets = profile.get("target_titles", [])
    parts["title"] = (1.0 if any(_overlap(t, job.get("title", "")) for t in targets) else 0.0) if targets else None

    # Components with no data are excluded and the remaining weights re-normalised (lower confidence).
    used = {k: v for k, v in parts.items() if v is not None}
    total_w = sum(w[k] for k in used)
    score = round(100 * sum(w[k] * v for k, v in used.items()) / total_w, 1) if total_w else 0.0
    confidence = "high" if total_w >= 70 else "medium" if total_w >= 40 else "low"

    flags = list(job.get("flags", []))
    if need and years + 3 < need:
        flags.append(f"Role asks for {need}+ years; profile shows about {years} (possible disqualifier)")
    if job.get("salary_max") and profile.get("salary_min") and job["salary_max"] < profile["salary_min"]:
        flags.append("Listed salary is below your minimum expectation")
    if profile.get("requires_sponsorship") and any("sponsor" in f.lower() for f in flags):
        flags.append("You need sponsorship but this employer appears not to offer it")

    strengths = [f"Matches {len(matched_req)}/{len(req)} required skills" if req else "No required skills could be detected"]
    if matched_pref:
        strengths.append(f"Also covers preferred skills: {', '.join(matched_pref)}")
    if need and years >= need:
        strengths.append(f"Meets the {need}+ year experience bar (~{years} years)")
    weaknesses = [f"Missing required: {', '.join(missing_req)}"] if missing_req else []
    if missing_pref:
        weaknesses.append(f"Missing preferred: {', '.join(missing_pref)}")

    return {
        "score": score,
        "confidence": confidence,
        "breakdown": {k: (None if v is None else round(v, 2)) for k, v in parts.items()},
        "weights_used": {k: w[k] for k in used},
        "matched_required": matched_req, "missing_required": missing_req,
        "matched_preferred": matched_pref, "missing_preferred": missing_pref,
        "candidate_years": years,
        "strengths": strengths, "weaknesses": weaknesses, "flags": flags,
        "explanation": " ".join(x.rstrip(".") + "." for x in strengths + weaknesses)
        + f" Score {score}/100 ({confidence} confidence) is an estimate, not a hiring prediction.",
    }
