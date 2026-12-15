"""Real job-board providers. All use public, documented endpoints (Greenhouse Job Board API, Lever Postings API,
Arbeitnow) or a keyed API (Adzuna). Requests are low-volume and failures surface as SourceError."""
from __future__ import annotations

import html
import re
from datetime import datetime, timezone

import httpx

from .base import RawJob, SourceError


def strip_html(s: str) -> str:
    s = html.unescape(s or "")
    s = re.sub(r"</(p|li|h\d|div|ul|ol)>|<br\s*/?>", "\n", s, flags=re.I)
    s = html.unescape(re.sub(r"<[^>]+>", "", s))
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def _matches(query: str, *texts: str) -> bool:
    terms = [t for t in re.split(r"\W+", query.lower()) if len(t) > 1]
    hay = " ".join(texts).lower()
    return not terms or all(t in hay for t in terms) or any(t in hay for t in terms if len(t) > 3)


def _iso(ms_or_s) -> str:
    try:
        v = float(ms_or_s)
        v = v / 1000 if v > 1e11 else v
        return datetime.fromtimestamp(v, timezone.utc).date().isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


class _Http:
    def __init__(self, client: httpx.Client | None = None):
        self.http = client or httpx.Client(timeout=15, headers={"User-Agent": "JobPilotAI/1.0"})

    def get_json(self, url: str, label: str, **params):
        try:
            r = self.http.get(url, params=params or None)
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise SourceError(f"{label}: {exc}") from exc


class GreenhouseSource(_Http):
    """https://developers.greenhouse.io/job-board.html - public boards, one token per company."""
    name = "greenhouse"

    def __init__(self, boards=(), client=None):
        super().__init__(client)
        self.boards = tuple(boards)

    def search(self, query, location="", remote=None, limit=25):
        if not self.boards:
            raise SourceError("greenhouse: no boards configured (set GREENHOUSE_BOARDS)")
        out: list[RawJob] = []
        for board in self.boards:
            data = self.get_json(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs", f"greenhouse/{board}", content="true")
            for j in data.get("jobs", []):
                loc = (j.get("location") or {}).get("name", "")
                desc = strip_html(j.get("content", ""))
                if not _matches(query, j.get("title", ""), desc) or (location and location.lower() not in loc.lower() and "remote" not in loc.lower()):
                    continue
                out.append(RawJob("greenhouse", str(j["id"]), j["title"], j.get("company_name") or board.replace("-", " ").title(), desc, loc,
                                  j.get("absolute_url", ""), "remote" if "remote" in loc.lower() else "", posted_at=(j.get("updated_at") or "")[:10]))
        return out[:limit]


class LeverSource(_Http):
    """https://github.com/lever/postings-api - public postings per company site."""
    name = "lever"

    def __init__(self, companies=(), client=None):
        super().__init__(client)
        self.companies = tuple(companies)

    def search(self, query, location="", remote=None, limit=25):
        if not self.companies:
            raise SourceError("lever: no companies configured (set LEVER_COMPANIES)")
        out: list[RawJob] = []
        for co in self.companies:
            data = self.get_json(f"https://api.lever.co/v0/postings/{co}", f"lever/{co}", mode="json")
            for j in data if isinstance(data, list) else []:
                cat = j.get("categories") or {}
                loc, desc = cat.get("location", ""), j.get("descriptionPlain") or strip_html(j.get("description", ""))
                if not _matches(query, j.get("text", ""), desc) or (location and location.lower() not in loc.lower() and "remote" not in loc.lower()):
                    continue
                sal = j.get("salaryRange") or {}
                out.append(RawJob("lever", j["id"], j["text"], co.replace("-", " ").title(), desc, loc, j.get("hostedUrl", ""),
                                  (j.get("workplaceType") or "").replace("onsite", "onsite"), sal.get("min"), sal.get("max"),
                                  (cat.get("commitment") or "").lower(), _iso(j.get("createdAt"))))
        return out[:limit]


class ArbeitnowSource(_Http):
    """https://www.arbeitnow.com/api/job-board-api - free feed, no key; remote and EU-focused."""
    name = "arbeitnow"

    def search(self, query, location="", remote=None, limit=25):
        data = self.get_json("https://www.arbeitnow.com/api/job-board-api", "arbeitnow")
        out = []
        for j in data.get("data", []):
            desc = strip_html(j.get("description", ""))
            loc = j.get("location", "")
            if not _matches(query, j.get("title", ""), desc, " ".join(j.get("tags", []))):
                continue
            if remote is True and not j.get("remote"):
                continue
            if location and location.lower() not in loc.lower() and not j.get("remote"):
                continue
            out.append(RawJob("arbeitnow", j["slug"], j["title"], j["company_name"], desc, loc, j.get("url", ""),
                              "remote" if j.get("remote") else "", employment_type=", ".join(j.get("job_types", [])).lower(),
                              posted_at=_iso(j.get("created_at"))))
        return out[:limit]


class AdzunaSource(_Http):
    """https://developer.adzuna.com - needs ADZUNA_APP_ID / ADZUNA_APP_KEY (free tier available)."""
    name = "adzuna"

    def __init__(self, app_id="", app_key="", country="us", client=None):
        super().__init__(client)
        self.app_id, self.app_key, self.country = app_id, app_key, country

    def search(self, query, location="", remote=None, limit=25):
        if not (self.app_id and self.app_key):
            raise SourceError("adzuna: ADZUNA_APP_ID / ADZUNA_APP_KEY not set")
        q = f"{query} remote" if remote else query
        params = {"app_id": self.app_id, "app_key": self.app_key, "what": q, "results_per_page": min(limit, 50), "content-type": "application/json"}
        if location:
            params["where"] = location
        data = self.get_json(f"https://api.adzuna.com/v1/api/jobs/{self.country}/search/1", "adzuna", **params)
        return [RawJob("adzuna", str(j["id"]), j["title"], (j.get("company") or {}).get("display_name", ""), strip_html(j.get("description", "")),
                       (j.get("location") or {}).get("display_name", ""), j.get("redirect_url", ""),
                       salary_min=int(j["salary_min"]) if j.get("salary_min") else None, salary_max=int(j["salary_max"]) if j.get("salary_max") else None,
                       employment_type=(j.get("contract_time") or "").replace("_", "-"), posted_at=(j.get("created") or "")[:10])
                for j in data.get("results", [])[:limit]]
