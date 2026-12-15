"""Years-of-experience calculation from profile entries (merged intervals, so overlaps aren't double counted)."""
from __future__ import annotations

import re
from datetime import date


def _to_month(value: str, default_end: bool = False) -> int | None:
    v = (value or "").strip().lower()
    if v in {"present", "current", "now", "ongoing"} or (not v and default_end):
        t = date.today()
        return t.year * 12 + t.month - 1
    m = re.match(r"(\d{4})(?:[-/](\d{1,2}))?", v)
    if not m:
        return None
    return int(m.group(1)) * 12 + (int(m.group(2)) - 1 if m.group(2) else 0)


def total_years(experience: list[dict]) -> float:
    spans = []
    for e in experience:
        s, f = _to_month(e.get("start", "")), _to_month(e.get("end", ""), default_end=True)
        if s is not None and f is not None and f >= s:
            spans.append((s, f))
    spans.sort()
    months, cur_s, cur_e = 0, None, None
    for s, f in spans:
        if cur_e is None or s > cur_e:
            if cur_e is not None:
                months += cur_e - cur_s
            cur_s, cur_e = s, f
        else:
            cur_e = max(cur_e, f)
    if cur_e is not None:
        months += cur_e - cur_s
    return round(months / 12, 1)


def years_with_skill(experience: list[dict], skill: str) -> float | None:
    """Years of roles whose title/bullets mention the skill; None if never mentioned."""
    from .skills import extract_skills
    rel = [e for e in experience if skill in extract_skills(" ".join([e.get("title", "")] + list(e.get("bullets", []))))]
    return total_years(rel) if rel else None
