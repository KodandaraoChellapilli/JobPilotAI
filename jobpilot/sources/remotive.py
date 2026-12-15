"""Remotive public API (https://remotive.com/api/remote-jobs) - an official, documented feed.
Please keep request volume low and attribute Remotive when displaying listings."""
from __future__ import annotations

import re

import httpx

from .base import RawJob, SourceError


def _strip_html(s: str) -> str:
    s = re.sub(r"</(p|li|h\d|br|div)>|<br\s*/?>", "\n", s or "", flags=re.I)
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"<[^>]+>", "", s)).strip()


class RemotiveSource:
    name = "remotive"
    URL = "https://remotive.com/api/remote-jobs"

    def search(self, query: str, location: str = "", remote: bool | None = None, limit: int = 25) -> list[RawJob]:
        try:
            r = httpx.get(self.URL, params={"search": query, "limit": limit}, timeout=15)
            r.raise_for_status()
            jobs = r.json().get("jobs", [])
        except (httpx.HTTPError, ValueError) as exc:
            raise SourceError(f"remotive: {exc}") from exc
        return [
            RawJob("remotive", str(j["id"]), j["title"], j["company_name"], _strip_html(j.get("description", "")),
                   j.get("candidate_required_location", "Remote"), j.get("url", ""), "remote",
                   employment_type=(j.get("job_type") or "").replace("_", "-"), posted_at=j.get("publication_date", ""))
            for j in jobs[:limit]
        ]
