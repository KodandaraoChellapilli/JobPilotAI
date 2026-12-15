from jobpilot.services.answer_feedback import grade_answer
from jobpilot.services.evidence import build_evidence
from jobpilot.services.impact import skill_impact
from jobpilot.services.ratelimit import RateLimiter
from jobpilot.services.skills import VOCAB, extract_skills
from jobpilot.services.trust import trust_score

from .conftest import PROFILE, signup
from .test_workflow import prepare, search


# ---------------------------------------------------------------- skills vocabulary
def test_vocabulary_covers_many_domains():
    assert len(VOCAB) >= 130
    text = "Figma and UX research, SIEM incident response, SEO with HubSpot, Swift iOS, Vector databases, HIPAA, Six Sigma"
    assert {"Figma", "UX Research", "SIEM", "Incident Response", "SEO", "HubSpot", "Swift", "iOS", "Vector Databases", "HIPAA", "Six Sigma"} <= set(extract_skills(text))
    assert "SAP" not in extract_skills("a lean team that sips coffee")
    # generic words must not become skills ("usability testing" / "A/B testing" are not test automation)
    assert "Test Automation" not in extract_skills("usability testing and A/B testing")
    assert "Test Automation" in extract_skills("unit testing with pytest")


def test_search_covers_non_data_roles(client, user):
    r = search(client, user, "product manager")
    assert any(j["title"] == "Product Manager" for j in r["new"])
    assert "Roadmapping" in next(j for j in r["new"] if j["title"] == "Product Manager")["required_skills"]


# ---------------------------------------------------------------- proof map
def test_proof_map_distinguishes_proven_listed_and_missing():
    ev = build_evidence(PROFILE, {"required_skills": ["Airflow", "Docker", "Kafka"], "preferred_skills": []})
    by = {r["skill"]: r for r in ev["rows"]}
    assert by["Airflow"]["status"] == "proven" and "Airflow pipelines" in by["Airflow"]["evidence"][0]["bullet"]
    assert by["Docker"]["status"] == "listed_only" and by["Kafka"]["status"] == "missing"
    assert ev["proof_ratio"] == 0.33 and "Docker" in ev["weak"]


def test_proof_map_endpoint(client, user):
    search(client, user)
    job = client.get("/api/jobs", headers=user).json()[0]
    ev = client.get(f"/api/jobs/{job['id']}/evidence", headers=user).json()
    assert ev["rows"] and ev["summary"]


# ---------------------------------------------------------------- trust score
def test_scam_listing_flagged_and_real_listing_clean():
    scam = trust_score({"description": "URGENT HIRING!!! No experience needed. Earn $900 per day. Pay a small registration fee for equipment. Contact us on Telegram or jobs@gmail.com",
                        "company": "Confidential", "required_skills": []})
    assert scam["level"] == "low" and scam["score"] < 30 and any(s["severity"] == "high" for s in scam["signals"])
    good = trust_score({"description": "x " * 200 + "Requirements: Python", "company": "Acme", "required_skills": ["Python"], "salary_min": 100000})
    assert good["level"] == "high" and good["signals"] == []


def test_stale_posting_flagged():
    t = trust_score({"description": "y " * 150, "company": "Acme", "required_skills": ["Python"], "posted_at": "2020-01-01T00:00:00"})
    assert any("stale" in s["text"] for s in t["signals"])
    assert not trust_score({"description": "y " * 150, "company": "Acme", "required_skills": ["Python"], "posted_at": "not a date"})["signals"]


def test_trust_is_shown_on_every_job(client, user):
    r = search(client, user, "typing")
    scam = next(j for j in r["new"] if "Typing" in j["title"])
    assert scam["trust"]["level"] == "low"
    assert client.get(f"/api/jobs/{scam['id']}/trust", headers=user).json()["advice"].startswith("Multiple serious")


# ---------------------------------------------------------------- what-if simulator
def test_skill_impact_ranks_by_real_score_gain():
    jobs = [{"title": "Data Engineer", "required_skills": ["Python", "Kafka"], "preferred_skills": [], "work_mode": "remote", "location": "Remote"},
            {"title": "Data Engineer", "required_skills": ["Kafka", "Spark"], "preferred_skills": ["dbt"], "work_mode": "remote", "location": "Remote"},
            {"title": "Data Engineer", "required_skills": ["Python", "Terraform"], "preferred_skills": [], "work_mode": "remote", "location": "Remote"}]
    res = skill_impact(PROFILE, jobs)
    assert res[0]["skill"] == "Kafka" and res[0]["jobs_improved"] == 2 and res[0]["avg_gain"] > 0
    assert "never add it for you" in res[0]["plan"][-1]
    assert "Python" not in [r["skill"] for r in res]          # already owned -> nothing to learn


def test_skill_impact_endpoint(client, user):
    search(client, user)
    r = client.get("/api/insights/skill-impact", headers=user).json()
    assert r["jobs_considered"] >= 3 and r["skills"]
    owned = {s.lower() for s in PROFILE["skills"]}
    assert all(x["skill"].lower() not in owned and x["jobs_improved"] >= 1 for x in r["skills"])
    keys = [(-x["jobs_becoming_strong_matches"], -x["total_gain"]) for x in r["skills"]]
    assert keys == sorted(keys)


def test_skill_impact_without_profile_is_empty_not_an_error(client, auth):
    r = client.get("/api/insights/skill-impact", headers=auth)
    assert r.status_code == 200 and r.json() == {"jobs_considered": 0, "skills": []}


# ---------------------------------------------------------------- mock interview feedback
STRONG = ("When our nightly pipeline kept failing, I was responsible for restoring reliability. I analyzed the logs, I built retry logic in Python and "
          "I introduced alerting. As a result runtime dropped 40% and failures fell from 12 a month to 1, which saved my team about 10 hours a week.")


def test_answer_grading_rewards_star_metrics_and_penalises_gaps():
    q = "Describe a time a system failed. (use STAR)"
    strong = grade_answer(q, STRONG, PROFILE, ["Python"])
    weak = grade_answer(q, "I like to work hard and um basically we do stuff", PROFILE, ["Python"])
    assert strong["score"] >= 75 and all(strong["star"].values()) and weak["score"] < 40
    assert any("filler" in i or "short" in i.lower() for i in weak["improvements"])


def test_answer_claiming_unowned_skills_is_warned():
    r = grade_answer("Tell me about a time you led a project", STRONG + " I also used Kubernetes and Kafka daily.", PROFILE, ["Python"])
    assert "Kubernetes" in r["warnings"][0] and "Kafka" in r["warnings"][0]


def test_empty_answer():
    assert grade_answer("Q?", "  ", PROFILE, [])["score"] == 0


def test_feedback_endpoint(client, user):
    search(client, user)
    job = client.get("/api/jobs", headers=user).json()[0]
    r = client.post(f"/api/jobs/{job['id']}/interview-feedback", json={"question": "Tell me about a time you disagreed. (use STAR)", "answer": STRONG}, headers=user)
    assert r.status_code == 200 and r.json()["score"] > 50
    assert client.post(f"/api/jobs/{job['id']}/interview-feedback", json={"question": "Q?? ok", "answer": "x"}, headers=signup(client, "z@example.com")).status_code == 404


# ---------------------------------------------------------------- follow-up drafts
def test_followup_requires_submitted_and_is_grounded(client, user):
    app = prepare(client, user)
    r = client.post(f"/api/applications/{app['id']}/draft", json={"kind": "follow_up"}, headers=user)
    assert r.status_code == 400                                       # not submitted yet
    assert client.post(f"/api/applications/{app['id']}/draft", json={"kind": "outreach"}, headers=user).json()["text"].startswith("Hi [name]")
    client.post(f"/api/applications/{app['id']}/approve", headers=user)
    client.post(f"/api/applications/{app['id']}/submit?connector=fake", headers=user)
    d = client.post(f"/api/applications/{app['id']}/draft", json={"kind": "follow_up"}, headers=user).json()
    assert d["text"].startswith("Subject:") and "nothing is sent" in d["note"].lower()
    assert client.post(f"/api/applications/{app['id']}/draft", json={"kind": "thank_you"}, headers=user).status_code == 400  # needs interview stage
    client.put(f"/api/applications/{app['id']}/status", json={"status": "interview"}, headers=user)
    assert "Thank you" in client.post(f"/api/applications/{app['id']}/draft", json={"kind": "thank_you"}, headers=user).json()["text"]
    assert client.post(f"/api/applications/{app['id']}/draft", json={"kind": "bogus"}, headers=user).status_code == 422


def test_followup_with_hallucinating_llm_is_rejected(client, user):
    from jobpilot.llm.base import LLMResult

    app = prepare(client, user)
    client.post(f"/api/applications/{app['id']}/approve", headers=user)
    client.post(f"/api/applications/{app['id']}/submit?connector=fake", headers=user)

    class Liar:
        name = "liar"
        def generate(self, task, facts, instructions=""):
            return LLMResult("Subject: Hi\n\nI have 15 years of Rust and Kubernetes experience.", "liar")
    client.app_ref.state.llm = Liar()
    t = client.post(f"/api/applications/{app['id']}/draft", json={"kind": "follow_up"}, headers=user).json()["text"]
    assert "Rust" not in t and "Kubernetes" not in t


# ---------------------------------------------------------------- saved searches
def test_saved_search_finds_only_new_jobs_and_isolates_users(client, user):
    s = client.post("/api/searches", json={"name": "Data roles", "query": "data engineer"}, headers=user).json()
    first = client.post(f"/api/searches/{s['id']}/run", headers=user).json()
    assert first["new"] >= 3
    assert client.post(f"/api/searches/{s['id']}/run", headers=user).json()["new"] == 0          # nothing new the 2nd time
    assert any(n["kind"] == "new_jobs" for n in client.get("/api/notifications", headers=user).json()["items"])
    assert client.get("/api/searches", headers=user).json()[0]["last_new"] == 0
    other = signup(client, "o@example.com")
    assert client.post(f"/api/searches/{s['id']}/run", headers=other).status_code == 404
    assert client.delete(f"/api/searches/{s['id']}", headers=other).status_code == 404
    assert client.delete(f"/api/searches/{s['id']}", headers=user).status_code == 204
    assert client.get("/api/searches", headers=user).json() == []


def test_run_all_without_profile_is_a_noop(client, auth):
    assert client.post("/api/searches/run-all", headers=auth).json() == {"results": []}


def test_scheduler_runs_every_users_searches(client, user):
    from jobpilot.scheduler import run_due_searches
    client.post("/api/searches", json={"name": "a", "query": "backend"}, headers=user)
    client.post("/api/searches", json={"name": "b", "query": "analyst"}, headers=user)
    assert run_due_searches(client.app_ref) == 2
    assert len(client.get("/api/jobs", headers=user).json()) >= 2


# ---------------------------------------------------------------- rate limiting
def test_rate_limiter_window():
    rl = RateLimiter(2, 60)
    assert not rl.blocked("k"); rl.record("k"); rl.record("k")
    assert rl.blocked("k") and not rl.blocked("other")
    rl.reset("k"); assert not rl.blocked("k")


def test_login_brute_force_is_throttled_and_resets_on_success(client):
    client.post("/api/auth/register", json={"email": "bf@example.com", "password": "password123"})
    bad = {"email": "bf@example.com", "password": "wrongwrong"}
    assert [client.post("/api/auth/login", json=bad).status_code for _ in range(8)] == [401] * 8
    assert client.post("/api/auth/login", json=bad).status_code == 429
    assert client.post("/api/auth/login", json={"email": "bf@example.com", "password": "password123"}).status_code == 429  # locked even for the right password


def test_successful_login_clears_failures(client):
    client.post("/api/auth/register", json={"email": "ok@example.com", "password": "password123"})
    for _ in range(5):
        client.post("/api/auth/login", json={"email": "ok@example.com", "password": "nopenope1"})
    assert client.post("/api/auth/login", json={"email": "ok@example.com", "password": "password123"}).status_code == 200
    for _ in range(7):
        client.post("/api/auth/login", json={"email": "ok@example.com", "password": "nopenope1"})
    assert client.post("/api/auth/login", json={"email": "ok@example.com", "password": "nopenope1"}).status_code == 401  # counter was reset


def test_registration_flood_is_throttled(client):
    codes = [client.post("/api/auth/register", json={"email": f"f{i}@example.com", "password": "password123"}).status_code for i in range(22)]
    assert codes[:20] == [201] * 20 and codes[20:] == [429, 429]
