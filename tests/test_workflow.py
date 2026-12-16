from .conftest import PROFILE, signup


def search(client, user, q="data engineer"):
    r = client.post("/api/jobs/search", json={"query": q}, headers=user)
    assert r.status_code == 200, r.text
    return r.json()


def best_job(client, user):
    jobs = client.get("/api/jobs", headers=user).json()
    return jobs[0]


def test_auth_required_and_login(client):
    assert client.get("/api/profile").status_code == 401
    client.post("/api/auth/register", json={"email": "x@example.com", "password": "password123"})
    assert client.post("/api/auth/login", json={"email": "x@example.com", "password": "wrongwrong"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "x@example.com", "password": "password123"}).status_code == 200
    assert client.post("/api/auth/register", json={"email": "x@example.com", "password": "password123"}).status_code == 409
    assert client.get("/api/me", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_search_requires_profile(client, auth):
    assert client.post("/api/jobs/search", json={"query": "data"}, headers=auth).status_code == 400


def test_search_ranks_and_dedupes(client, user):
    r = search(client, user)
    scores = [j["score"] for j in r["new"]]
    assert scores == sorted(scores, reverse=True) and r["new"][0]["title"].endswith("Data Engineer")
    assert r["duplicates_skipped"] == 1                      # 'Sr. Data Engineer' re-listing collapsed
    again = search(client, user)
    assert again["new"] == [] and again["duplicates_skipped"] >= len(r["new"])  # repeated search adds nothing


def test_job_detail_explains_match(client, user):
    search(client, user)
    j = client.get(f"/api/jobs/{best_job(client, user)['id']}", headers=user).json()
    assert j["match"]["explanation"] and "missing_required" in j["match"] and j["description"]


def test_clearance_flag_detected(client, user):
    search(client, user, "staff")
    j = next(j for j in client.get("/api/jobs", headers=user).json() if j["title"].startswith("Staff"))
    full = client.get(f"/api/jobs/{j['id']}", headers=user).json()
    assert any("clearance" in f for f in full["match"]["flags"])


def test_tailored_resume_is_truthful_and_reports_gaps(client, user):
    search(client, user)
    job = best_job(client, user)
    r = client.post(f"/api/jobs/{job['id']}/resume", headers=user)
    assert r.status_code == 201
    rv = r.json()
    assert rv["approved"] is False and rv["report"]["fact_check"] == "passed"
    assert set(rv["content"]["skills"]) <= set(PROFILE["skills"])              # nothing invented
    assert rv["content"]["skills"][0] in job["required_skills"]                 # relevant skills first
    for kw in rv["report"]["missing_keywords"]:
        assert kw not in rv["content"]["skills"]
    exp = rv["content"]["experience"][0]["bullets"]
    assert exp[0].startswith("Built Airflow") and sorted(exp) == sorted(PROFILE["experience"][0]["bullets"])  # reordered only


def test_resume_versions_compare_export_and_approve(client, user):
    search(client, user)
    a = client.post("/api/resumes/base", headers=user).json()
    b = client.post(f"/api/jobs/{best_job(client, user)['id']}/resume", headers=user).json()
    assert client.get(f"/api/resumes/{a['id']}/compare/{b['id']}", headers=user).status_code == 200
    assert client.get(f"/api/resumes/{b['id']}/export?format=md", headers=user).text.startswith("# Vinny Test")
    assert client.get(f"/api/resumes/{b['id']}/export?format=pdf", headers=user).content.startswith(b"%PDF")
    assert client.get(f"/api/resumes/{b['id']}/export?format=rtf", headers=user).status_code == 400
    assert client.post(f"/api/resumes/{b['id']}/approve", headers=user).json()["approved"] is True
    assert len(client.get("/api/resumes", headers=user).json()) == 2


def prepare(client, user):
    search(client, user)
    job = best_job(client, user)
    r = client.post(f"/api/jobs/{job['id']}/prepare", headers=user)
    assert r.status_code == 201, r.text
    return r.json()


def test_prepare_application_and_duplicate_prevention(client, user):
    app = prepare(client, user)
    assert app["status"] == "awaiting_approval" and app["cover_letter"].startswith("Dear")
    assert app["answers"]["why_company"]["needs_review"] is True
    assert client.post(f"/api/jobs/{app['job_id']}/prepare", headers=user).status_code == 409


def test_missing_sensitive_answers_are_asked_not_guessed(client, auth):
    client.put("/api/profile", json=PROFILE, headers=auth)          # no work authorization / sponsorship / availability
    app = prepare(client, auth)
    assert app["status"] == "needs_info"
    keys = {m["key"] for m in app["missing_info"]}
    assert {"work_authorization", "sponsorship", "availability"} <= keys
    assert "work_authorization" not in app["answers"]
    assert client.post(f"/api/applications/{app['id']}/approve", headers=auth).status_code == 400
    r = client.put(f"/api/applications/{app['id']}/answers", headers=auth,
                   json={"answers": {"work_authorization": "US citizen", "sponsorship": "No", "availability": "Immediately"}})
    assert r.json()["status"] == "awaiting_approval" and not r.json()["missing_info"]
    assert client.get("/api/profile", headers=auth).json()["answers"]["availability"] == "Immediately"  # remembered


def test_cannot_submit_without_approval(client, user):
    app = prepare(client, user)
    assert client.post(f"/api/applications/{app['id']}/submit?connector=fake", headers=user).status_code == 400


def test_full_flow_confirmed_submission(client, user):
    app = prepare(client, user)
    assert client.post(f"/api/applications/{app['id']}/approve", headers=user).json()["status"] == "approved"
    r = client.post(f"/api/applications/{app['id']}/submit?connector=fake", headers=user).json()
    assert r["status"] == "submitted" and r["confirmation_ref"] == "CONF-123"
    assert client.put(f"/api/applications/{app['id']}/status", json={"status": "interview"}, headers=user).json()["status"] == "interview"
    assert client.post(f"/api/applications/{app['id']}/cancel", headers=user).status_code == 400
    a = client.get("/api/analytics", headers=user).json()
    assert a["confirmed"]["applications_submitted"] == 1 and a["confirmed"]["interview_rate_pct"] == 100.0
    assert "ESTIMATE" in a["estimates"]["basis"]


def test_click_without_confirmation_is_not_submitted(client, user, fake_connector):
    app = prepare(client, user)
    client.post(f"/api/applications/{app['id']}/approve", headers=user)
    fake_connector.mode = "unconfirmed"
    r = client.post(f"/api/applications/{app['id']}/submit?connector=fake", headers=user).json()
    assert r["status"] == "needs_verification" and not r["confirmation_ref"]
    assert client.put(f"/api/applications/{app['id']}/status", json={"status": "offer"}, headers=user).status_code == 400
    r = client.post(f"/api/applications/{app['id']}/confirm", json={"reference": "email receipt"}, headers=user).json()
    assert r["status"] == "submitted"


def test_manual_connector_never_claims_success(client, user):
    app = prepare(client, user)
    client.post(f"/api/applications/{app['id']}/approve", headers=user)
    assert client.post(f"/api/applications/{app['id']}/submit", headers=user).json()["status"] == "needs_verification"


def test_captcha_stops_and_failure_is_retryable(client, user, fake_connector):
    app = prepare(client, user)
    client.post(f"/api/applications/{app['id']}/approve", headers=user)
    fake_connector.mode = "captcha"
    assert client.post(f"/api/applications/{app['id']}/submit?connector=fake", headers=user).json()["status"] == "needs_manual"
    # separate application for the retry path
    search(client, user, "backend")
    j = next(j for j in client.get("/api/jobs", headers=user).json() if j["title"].startswith("Backend"))
    a2 = client.post(f"/api/jobs/{j['id']}/prepare", headers=user).json()
    client.post(f"/api/applications/{a2['id']}/approve", headers=user)
    fake_connector.mode = "error"
    assert client.post(f"/api/applications/{a2['id']}/submit?connector=fake", headers=user).json()["status"] == "failed"
    fake_connector.mode = "confirm"
    assert client.post(f"/api/applications/{a2['id']}/submit?connector=fake", headers=user).json()["status"] == "submitted"


def test_editing_after_approval_requires_reapproval(client, user):
    app = prepare(client, user)
    client.post(f"/api/applications/{app['id']}/approve", headers=user)
    r = client.put(f"/api/applications/{app['id']}/cover-letter", json={"text": "A brand new letter body."}, headers=user).json()
    assert r["status"] == "awaiting_approval"


def test_cancel_then_reprepare(client, user):
    app = prepare(client, user)
    assert client.post(f"/api/applications/{app['id']}/cancel", headers=user).json()["status"] == "cancelled"
    assert client.post(f"/api/jobs/{app['job_id']}/prepare", headers=user).status_code == 201


def test_notes_followups_export(client, user):
    app = prepare(client, user)
    r = client.patch(f"/api/applications/{app['id']}/notes", json={"notes": "ping recruiter", "follow_up_date": "2020-01-01"}, headers=user)
    assert r.json()["notes"] == "ping recruiter"
    assert client.patch(f"/api/applications/{app['id']}/notes", json={"follow_up_date": "tomorrow"}, headers=user).status_code == 400
    assert client.get("/api/notifications", headers=user).json()["due_followups"]
    assert "ping recruiter" in client.get("/api/applications/export", headers=user).text


def test_import_manual_job_and_interview_prep(client, user):
    r = client.post("/api/jobs/import", headers=user, json={"title": "Data Engineer", "company": "Initech",
                    "description": "Requirements:\n- Python, SQL, Kafka\nNice to have:\n- dbt"})
    assert r.status_code == 201 and r.json()["match"]["missing_required"] == ["Kafka"]
    prep = client.post(f"/api/jobs/{r.json()['id']}/interview-prep", headers=user).json()
    assert prep["questions"]["gap"] and prep["study_plan"] and "No verified company data" in prep["company_research"]


def test_account_isolation(client, user):
    app = prepare(client, user)
    other = signup(client, "other@example.com")
    assert client.get("/api/jobs", headers=other).json() == []
    assert client.get(f"/api/applications/{app['id']}", headers=other).status_code == 404
    assert client.post(f"/api/applications/{app['id']}/approve", headers=other).status_code == 404
    assert client.get(f"/api/jobs/{app['job_id']}", headers=other).status_code == 404
    assert client.post(f"/api/jobs/{app['job_id']}/prepare", headers=other).status_code == 404
    assert client.get("/api/profile", headers=other).json() is None


def test_plan_limit_enforced(client, user, monkeypatch):
    from jobpilot.config import PLANS
    monkeypatch.setitem(PLANS["free"], "daily_applications", 99)   # isolate the monthly cap (daily cap has its own test)
    client.put("/api/application-preferences", json={"daily_limit": 99}, headers=user)
    search(client, user, "a")  # matches every sample job
    jobs = client.get("/api/jobs", headers=user).json()
    limit = PLANS["free"]["applications_prepared"]
    assert len(jobs) > limit
    codes = [client.post(f"/api/jobs/{j['id']}/prepare", headers=user).status_code for j in jobs[: limit + 1]]
    assert codes[:limit] == [201] * limit and codes[limit] == 402
    assert client.get("/api/me", headers=user).json()["usage"]["used"]["applications_prepared"] == limit


def test_usage_and_audit_recorded(client, user):
    prepare(client, user)
    me = client.get("/api/me", headers=user).json()
    assert me["usage"]["used"]["llm_calls"] > 0 and me["usage"]["tokens_out"] > 0
    actions = {a["action"] for a in client.get("/api/audit", headers=user).json()}
    assert {"profile_updated", "application_prepared", "job_scored"} <= actions


def test_delete_account_erases_data(client, user):
    prepare(client, user)
    assert client.delete("/api/account", headers=user).status_code == 204
    assert client.get("/api/me", headers=user).status_code == 401
    from jobpilot import models as M
    with client.app_ref.state.session_factory() as db:
        for m in (M.Job, M.Application, M.Profile, M.ResumeVersion, M.Match, M.AuditLog, M.UsageRecord):
            assert db.query(m).count() == 0, m


def test_workflow_pipeline_stops_at_approval(client, user):
    r = client.post("/api/workflows", json={"query": "data", "min_score": 50, "max_prepare": 2}, headers=user)
    assert r.status_code == 202
    run = client.get(f"/api/workflows/{r.json()['id']}", headers=user).json()   # background task already ran
    assert run["status"] == "completed" and [s["status"] for s in run["steps"]] == ["done"] * 4
    apps = client.get("/api/applications", headers=user).json()
    assert 1 <= len(apps) <= 2 and all(a["status"] == "awaiting_approval" for a in apps)   # never auto-submitted
    assert any(n["kind"] == "workflow_done" for n in client.get("/api/notifications", headers=user).json()["items"])


def test_workflow_cancel_and_resume(client, user):
    run = client.post("/api/workflows", json={"query": "data"}, headers=user).json()
    assert client.post(f"/api/workflows/{run['id']}/cancel", headers=user).status_code == 409  # already completed
    # simulate an interruption: mark a run failed mid-way, then resume
    from jobpilot import models as M
    with client.app_ref.state.session_factory() as db:
        r = db.get(M.WorkflowRun, run["id"])
        r.status = "failed"
        steps = [dict(s) for s in r.steps]
        steps[3]["status"] = "pending"
        r.steps = steps
        db.commit()
    for a in client.get("/api/applications", headers=user).json():
        client.post(f"/api/applications/{a['id']}/cancel", headers=user)
    assert client.post(f"/api/workflows/{run['id']}/resume", headers=user).status_code == 202
    assert client.get(f"/api/workflows/{run['id']}", headers=user).json()["status"] == "completed"


def test_failed_llm_degrades_gracefully(user, client):
    from jobpilot.llm.base import LLMError

    class Broken:
        name = "broken"
        def generate(self, *a, **k):
            raise LLMError("down")
    client.app_ref.state.llm = Broken()
    app = prepare(client, user)
    assert app["status"] == "awaiting_approval" and app["cover_letter"]


def test_hallucinating_llm_is_rejected(user, client):
    from jobpilot.llm.base import LLMResult

    class Liar:
        name = "liar"
        def generate(self, task, facts, instructions=""):
            return LLMResult("I have 20 years of Kubernetes and Rust experience.", "liar")
    client.app_ref.state.llm = Liar()
    app = prepare(client, user)
    assert "Kubernetes" not in app["cover_letter"] and "Rust" not in app["cover_letter"]
    rv = client.get(f"/api/resumes/{app['resume_version_id']}", headers=user).json()
    assert "Kubernetes" not in rv["content"]["summary"]
    assert any(a["action"] == "llm_output_rejected" for a in client.get("/api/audit", headers=user).json())


def test_source_failure_is_reported_not_fatal(client, user):
    from jobpilot.sources import SourceError

    class Down:
        name = "down"
        def search(self, *a, **k):
            raise SourceError("down: 503")
    client.app_ref.state.sources.append(Down())
    r = search(client, user)
    assert r["source_errors"] == ["down: 503"] and r["new"]


def test_new_user_without_profile_can_load_every_dashboard_endpoint(client, auth):
    """Regression: analytics used to 500 for users with no profile, which blanked the whole UI after sign-up."""
    for path in ("/api/me", "/api/analytics", "/api/notifications", "/api/workflows", "/api/jobs", "/api/applications", "/api/audit", "/api/resumes", "/api/profile"):
        assert client.get(path, headers=auth).status_code == 200, path
