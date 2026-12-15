import httpx
import pytest

from jobpilot.sources import SourceError, build_sources
from jobpilot.sources.boards import AdzunaSource, ArbeitnowSource, GreenhouseSource, LeverSource, strip_html

from .conftest import signup
from .test_workflow import search


def mock(routes):
    def h(req: httpx.Request):
        for frag, payload in routes.items():
            if frag in str(req.url):
                return httpx.Response(payload[0], json=payload[1]) if isinstance(payload, tuple) else httpx.Response(200, json=payload)
        return httpx.Response(404, json={})
    return httpx.Client(transport=httpx.MockTransport(h))


GH = {"jobs": [
    {"id": 101, "title": "Senior Data Engineer", "location": {"name": "Remote - US"}, "absolute_url": "https://boards.greenhouse.io/acme/jobs/101",
     "updated_at": "2026-12-10T10:00:00-05:00",
     "content": "&lt;p&gt;We need Python, SQL and Airflow. 5+ years. &lt;b&gt;$150,000 - $180,000&lt;/b&gt;&lt;/p&gt;&lt;ul&gt;&lt;li&gt;Snowflake&lt;/li&gt;&lt;/ul&gt;"},
    {"id": 102, "title": "Office Manager", "location": {"name": "Austin"}, "absolute_url": "u", "content": "&lt;p&gt;Run the office&lt;/p&gt;"}]}
LV = [{"id": "abc-1", "text": "Backend Engineer", "categories": {"location": "Berlin", "commitment": "Full-time"}, "descriptionPlain": "Python and Docker",
       "hostedUrl": "https://jobs.lever.co/acme/abc-1", "createdAt": 1765000000000, "workplaceType": "hybrid", "salaryRange": {"min": 90000, "max": 120000}}]
AN = {"data": [{"slug": "de-1", "company_name": "Nord", "title": "Data Engineer", "description": "<p>Python and Spark</p>", "remote": True,
                "url": "https://arbeitnow.com/jobs/de-1", "tags": ["data"], "job_types": ["Full Time"], "location": "Berlin", "created_at": 1765000000},
               {"slug": "x", "company_name": "Y", "title": "Plumber", "description": "pipes", "remote": False, "url": "u", "tags": [], "job_types": [], "location": "Rome", "created_at": 1}]}
AZ = {"results": [{"id": 9, "title": "Data Engineer", "company": {"display_name": "Bright"}, "location": {"display_name": "Chicago, IL"},
                   "description": "SQL and Python", "redirect_url": "https://adzuna.test/9", "salary_min": 100000.0, "salary_max": 130000.0,
                   "created": "2026-12-01T00:00:00Z", "contract_time": "full_time"}]}


def test_strip_html_handles_greenhouse_escaped_markup():
    assert strip_html("&lt;p&gt;Hi &amp;amp; bye&lt;/p&gt;&lt;li&gt;x&lt;/li&gt;") == "Hi & bye\nx"


def test_greenhouse_maps_fields_and_filters_by_query():
    jobs = GreenhouseSource(["acme"], mock({"boards-api.greenhouse.io": GH})).search("data engineer")
    assert [j.title for j in jobs] == ["Senior Data Engineer"]
    j = jobs[0]
    assert j.source == "greenhouse" and j.company == "Acme" and j.work_mode == "remote" and "Snowflake" in j.description and "<" not in j.description
    assert j.posted_at == "2026-12-10" and j.url.startswith("https://boards.greenhouse.io")


def test_lever_maps_salary_workplace_and_date():
    j = LeverSource(["acme"], mock({"api.lever.co": LV})).search("backend")[0]
    assert (j.salary_min, j.salary_max, j.work_mode, j.employment_type) == (90000, 120000, "hybrid", "full-time")
    assert j.posted_at.startswith("2025-12")


def test_arbeitnow_filters_remote_and_query():
    src = ArbeitnowSource(mock({"arbeitnow.com": AN}))
    assert [j.title for j in src.search("data", remote=True)] == ["Data Engineer"]
    assert src.search("plumber", remote=True) == []


def test_adzuna_needs_keys_then_maps_salary():
    with pytest.raises(SourceError, match="not set"):
        AdzunaSource().search("x")
    src = AdzunaSource("id", "key", "us", mock({"api.adzuna.com": AZ}))
    j = src.search("data engineer", "Chicago")[0]
    assert (j.salary_min, j.salary_max, j.company, j.employment_type) == (100000, 130000, "Bright", "full-time")


def test_unconfigured_and_failing_sources_raise_source_error_not_crash():
    with pytest.raises(SourceError, match="no boards"):
        GreenhouseSource([]).search("x")
    with pytest.raises(SourceError, match="greenhouse/acme"):
        GreenhouseSource(["acme"], mock({"boards-api": (500, {})})).search("x")


def test_build_sources_wires_settings():
    from jobpilot.config import Settings
    s = Settings(greenhouse_boards=("a", "b"), lever_companies=("c",), adzuna_app_id="i", adzuna_app_key="k")
    built = {x.name: x for x in build_sources(["sample", "greenhouse", "lever", "adzuna", "arbeitnow", "nope"], s)}
    assert set(built) == {"sample", "greenhouse", "lever", "adzuna", "arbeitnow"}
    assert built["greenhouse"].boards == ("a", "b") and built["adzuna"].app_id == "i"


def test_search_stores_real_provider_jobs_and_reports_failing_source(client, user):
    client.app_ref.state.sources = [GreenhouseSource(["acme"], mock({"boards-api.greenhouse.io": GH})), GreenhouseSource([])]
    r = client.post("/api/jobs/search", json={"query": "data engineer"}, headers=user).json()
    assert [j["title"] for j in r["new"]] == ["Senior Data Engineer"] and r["new"][0]["salary_min"] == 150000
    assert any("no boards" in e for e in r["source_errors"])


# ---- filters & recommendations
def test_job_filters(client, user):
    search(client, user, "a")
    allj = client.get("/api/jobs", headers=user).json()
    assert len(allj) >= 6
    remote = client.get("/api/jobs?work_mode=remote", headers=user).json()
    assert remote and all(j["work_mode"] == "remote" for j in remote) and len(remote) < len(allj)
    paid = client.get("/api/jobs?salary_min=140000", headers=user).json()
    assert all((j["salary_max"] or j["salary_min"] or 0) >= 140000 for j in paid)
    sk = client.get("/api/jobs?skill=python", headers=user).json()
    assert sk and all("python" in {s.lower() for s in j["required_skills"] + j["preferred_skills"]} for j in sk)
    top = client.get("/api/jobs?min_score=70", headers=user).json()
    assert all(j["score"] >= 70 for j in top)
    page = client.get("/api/jobs?limit=2&offset=1", headers=user).json()
    assert [j["id"] for j in page] == [j["id"] for j in allj[1:3]]
    by_sal = client.get("/api/jobs?sort=salary", headers=user).json()
    sal = [(j["salary_max"] or j["salary_min"] or 0) for j in by_sal]
    assert sal == sorted(sal, reverse=True)
    assert client.get("/api/jobs?q=zzzznomatch", headers=user).json() == []


def test_recommendations_are_explained_exclude_applied_and_respect_isolation(client, user):
    search(client, user, "a")
    rec = client.get("/api/jobs/recommendations?limit=5", headers=user).json()
    assert 0 < len(rec["recommendations"]) <= 5 and rec["suggested_searches"]
    ranks = [r["rank"] for r in rec["recommendations"]]
    assert ranks == sorted(ranks, reverse=True)
    first = rec["recommendations"][0]
    assert first["reasons"] and {"job", "score", "rank", "concerns"} <= set(first)
    client.post(f"/api/jobs/{first['job']['id']}/prepare", headers=user)
    again = client.get("/api/jobs/recommendations", headers=user).json()
    assert first["job"]["id"] not in [r["job"]["id"] for r in again["recommendations"]]
    other = signup(client, "o@x.com")
    assert client.get("/api/jobs/recommendations", headers=other).status_code == 400      # no profile -> clear error
