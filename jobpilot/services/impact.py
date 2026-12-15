"""Skill what-if simulator: which ONE skill would lift your match scores the most across the jobs you care about?"""
from __future__ import annotations

from collections import Counter

from .matching import score_match

THRESHOLD = 75  # "strong match" line (same as Settings.high_match_threshold default)


def skill_impact(profile: dict, jobs: list[dict], top: int = 10) -> list[dict]:
    have = {s.lower() for s in profile.get("skills", [])}
    freq = Counter(s for j in jobs for s in j.get("required_skills", []) + j.get("preferred_skills", []) if s.lower() not in have)
    base = [score_match(profile, j)["score"] for j in jobs]
    out = []
    for skill, n in freq.most_common(25):
        boosted = {**profile, "skills": [*profile.get("skills", []), skill]}
        deltas = [score_match(boosted, j)["score"] - b for j, b in zip(jobs, base, strict=True)]
        gains = [d for d in deltas if d > 0]
        crossing = sum(1 for d, b in zip(deltas, base, strict=True) if b < THRESHOLD <= b + d)
        out.append({
            "skill": skill, "requested_in_jobs": n, "jobs_improved": len(gains),
            "avg_gain": round(sum(gains) / len(gains), 1) if gains else 0.0,
            "total_gain": round(sum(gains), 1), "jobs_becoming_strong_matches": crossing,
            "plan": [f"Learn the fundamentals of {skill} (1-2 weeks of focused study).",
                     f"Build a small real project that uses {skill} and publish it.",
                     f"Only after you can discuss it with evidence, add {skill} to your profile - the agent will never add it for you."],
        })
    out.sort(key=lambda r: (-r["jobs_becoming_strong_matches"], -r["total_gain"]))
    return out[:top]
