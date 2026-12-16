from datetime import date

from .conftest import PROFILE, signup
from .test_workflow import search


def run_agent(client, h):
    r = client.post("/api/career/agent/run", headers=h)
    assert r.status_code == 202, r.text
    return client.get(f"/api/workflows/{r.json()['id']}", headers=h).json()     # TestClient runs background tasks before returning


def test_agent_run_finds_ranks_and_briefs_without_preparing_by_default(client, user):
    run = run_agent(client, user)
    assert run["kind"] == "career_agent" and run["status"] == "completed", run
    assert [s["name"] for s in run["steps"]] == ["scan", "rank", "prepare_top", "followups", "brief"]
    assert all(s["status"] == "done" for s in run["steps"])
    assert run["state"]["new_jobs"] > 0 and run["state"]["ranked"] and run["state"]["prepared"] == []
    assert "auto-prepare is off" in run["steps"][2]["detail"]
    assert client.get("/api/applications", headers=user).json() == []
    acts = [a["action"] for a in client.get("/api/audit?limit=200", headers=user).json()]
    assert {"career_agent_started", "career_agent_completed", "jobs_discovered", "job_scored"} <= set(acts)


def test_agent_auto_prepare_stops_at_approval_and_respects_limits(client, user):
    client.put("/api/application-preferences", json={"auto_prepare": True, "max_per_run": 10, "daily_limit": 2, "min_score": 10}, headers=user)
    run = run_agent(client, user)
    apps = client.get("/api/applications", headers=user).json()
    assert len(apps) == 2 == len(run["state"]["prepared"])
    assert {a["status"] for a in apps} <= {"awaiting_approval", "needs_info"}            # never approved or submitted
    assert "stopped" in run["steps"][2]["detail"]


def test_agent_drafts_due_followups(client, user):
    search(client, user, "a")
    job = client.get("/api/jobs", headers=user).json()[0]
    app = client.post(f"/api/jobs/{job['id']}/prepare", headers=user).json()
    client.post(f"/api/applications/{app['id']}/approve", headers=user)
    client.post(f"/api/applications/{app['id']}/confirm", json={"reference": "R"}, headers=user)
    client.patch(f"/api/applications/{app['id']}/notes", json={"follow_up_date": date.today().isoformat()}, headers=user)
    run = run_agent(client, user)
    assert run["state"]["followup_drafts"] and run["state"]["followup_drafts"][0]["application_id"] == app["id"]
    assert "Subject:" in run["state"]["followup_drafts"][0]["text"]


def test_agent_runs_are_metered_and_need_a_profile(client, user, auth):
    assert [client.post("/api/career/agent/run", headers=user).status_code for _ in range(3)] == [202, 202, 402]
    other = signup(client, "n@x.com")
    assert client.post("/api/career/agent/run", headers=other).status_code == 400


def test_brief_orders_next_actions(client, user):
    client.put("/api/application-preferences", json={"auto_prepare": True, "min_score": 10}, headers=user)
    run_agent(client, user)
    b = client.get("/api/career/brief", headers=user).json()
    assert b["actions"] and [a["priority"] for a in b["actions"]] == sorted(a["priority"] for a in b["actions"])
    assert any(a["type"] == "application" for a in b["actions"]) and b["progress"]["applications"] >= 1


def test_roadmap_is_built_from_real_postings(client, user):
    empty = client.get("/api/career/roadmap", headers=user).json()
    assert empty["phases"] == [] and "Search for jobs" in empty["note"]
    search(client, user, "a")
    r = client.get("/api/career/roadmap", headers=user).json()
    assert r["jobs_analyzed"] > 0 and r["phases"] and r["readiness"] is not None
    have = {s.lower() for s in PROFILE["skills"]}
    for phase in r["phases"]:
        for it in phase["items"]:
            assert it["skill"].lower() not in have and it["resources"][0]["url"].startswith("https://")


def test_salary_estimate_uses_only_collected_postings(client, user):
    none = client.get("/api/career/salary?title=Data Engineer", headers=user).json()
    assert none["sample_size"] == 0 and none["median"] is None and none["confidence"] == "none" and none["advice"]
    for i, (lo, hi) in enumerate([(100000, 120000), (130000, 150000), (160000, 180000)]):
        client.post("/api/jobs/import", json={"title": "Data Engineer", "company": f"Co{i}", "description": f"Python SQL role number {i}. Salary ${lo:,} - ${hi:,}."}, headers=user)
    s = client.get("/api/career/salary?title=Senior Data Engineer", headers=user).json()
    assert s["sample_size"] == 3 and s["median"] == 140000 and s["low"] <= s["median"] <= s["high"] and s["confidence"] == "low"
    assert any("hint" in a for a in s["advice"])
    default = client.get("/api/career/salary", headers=user).json()
    assert default["title"] == "Data Engineer" and default["expectation"] == 120000


def test_company_research_aggregates_saved_postings_only(client, user):
    search(client, user, "a")
    company = client.get("/api/jobs", headers=user).json()[0]["company"]
    c = client.get(f"/api/career/company?name={company}", headers=user).json()
    assert c["open_roles"] >= 1 and c["roles"] and c["average_posting_trust"] is not None and all(x["url"].startswith("https://") for x in c["links"])
    unknown = client.get("/api/career/company?name=Nobody Inc", headers=user).json()
    assert unknown["open_roles"] == 0 and "nothing verified" in unknown["note"] and "top_skills" not in unknown


def test_dashboard_overview_and_isolation(client, user):
    search(client, user, "a")
    d = client.get("/api/dashboard", headers=user).json()
    assert d["discovery"]["jobs"] > 0 and d["discovery"]["average_match"] and d["recent_activity"]
    assert {"pipeline", "upcoming_interviews", "practice", "agent_runs", "resumes"} <= set(d)
    other = signup(client, "o@x.com")
    o = client.get("/api/dashboard", headers=other).json()
    assert o["discovery"]["jobs"] == 0 and o["agent_runs"] == [] and o["resumes"]["versions"] == 0
