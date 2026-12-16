"""Regression tests for the Phase 3 audit fixes."""
from types import SimpleNamespace

from sqlalchemy import event

from .conftest import PROFILE, signup
from .test_workflow import search


# ---------------------------------------------------------------- validated profile input
def test_malformed_experience_is_rejected_instead_of_crashing_resume_rendering_later(client, auth):
    bad = client.put("/api/profile", json={"experience": [{"company": "NoTitle"}]}, headers=auth)
    assert bad.status_code == 422
    assert client.put("/api/profile", json={"experience": [{"title": "Dev", "bullets": ["x" * 601]}]}, headers=auth).status_code == 422
    ok = client.put("/api/profile", json={**PROFILE, "experience": [{"title": "Engineer"}]}, headers=auth)   # minimal entry is fine
    assert ok.status_code == 200
    r = client.post("/api/resumes/base", headers=auth)
    assert r.status_code == 201 and "Engineer" in r.json()["text"]


def test_oversized_profile_fields_rejected(client, auth):
    assert client.put("/api/profile", json={"skills": [f"s{i}" for i in range(201)]}, headers=auth).status_code == 422
    assert client.put("/api/profile", json={"answers": {"k": "v" * 4001}}, headers=auth).status_code == 422
    assert client.post("/api/jobs/import", json={"title": "T", "company": "C", "description": "d" * 60_001}, headers=auth).status_code == 422


# ---------------------------------------------------------------- CSV formula injection
def test_csv_export_neutralises_formulas_from_untrusted_job_data(client, user):
    j = client.post("/api/jobs/import", headers=user, json={"title": '=HYPERLINK("http://evil","click")', "company": "+cmd|' /C calc'!A0",
                    "description": "Requirements:\n- Python, SQL\nA long enough description to be accepted by the API."}).json()
    app = client.post(f"/api/jobs/{j['id']}/prepare", headers=user).json()
    client.patch(f"/api/applications/{app['id']}/notes", json={"notes": "@SUM(1+1)"}, headers=user)
    csv_text = client.get("/api/applications/export", headers=user).text
    assert "'=HYPERLINK" in csv_text and "'+cmd" in csv_text and "'@SUM" in csv_text
    assert ",=HYPERLINK" not in csv_text and ",+cmd" not in csv_text


# ---------------------------------------------------------------- uploads
def test_resume_upload_limits(client, auth):
    big = client.post("/api/profile/parse-resume-file", headers=auth, files={"file": ("r.txt", b"a" * 5_000_100)})
    assert big.status_code == 413
    assert client.post("/api/profile/parse-resume-file", headers=auth, files={"file": ("r.exe", b"MZ")}).status_code == 415
    ok = client.post("/api/profile/parse-resume-file", headers=auth, files={"file": ("r.txt", b"Jane Doe\njane@x.com\n\nSkills\nPython, SQL\n")})
    assert ok.status_code == 200 and "Python" in ok.json()["skills"]


# ---------------------------------------------------------------- pipeline re-run
def test_workflow_rerun_scores_jobs_found_before_the_profile_existed(client, auth):
    j = client.post("/api/jobs/import", headers=auth, json={"title": "Data Engineer", "company": "Initech",
                    "description": "Requirements:\n- Python, SQL, Kafka\nNice to have:\n- dbt\nThis is a long enough description."}).json()
    assert client.get(f"/api/jobs/{j['id']}", headers=auth).json()["score"] is None        # imported with no profile -> unscored
    client.put("/api/profile", json=PROFILE, headers=auth)
    run = client.post("/api/workflows", json={"query": "kafka", "min_score": 0}, headers=auth).json()
    done = client.get(f"/api/workflows/{run['id']}", headers=auth).json()
    assert done["status"] == "completed" and "1 earlier unscored" in done["steps"][0]["detail"]
    assert client.get(f"/api/jobs/{j['id']}", headers=auth).json()["score"] is not None


# ---------------------------------------------------------------- performance: no N+1
def test_job_list_uses_constant_number_of_queries(client, user):
    search(client, user, "a")                                         # ~15 jobs
    n_jobs = len(client.get("/api/jobs", headers=user).json())
    assert n_jobs >= 10
    stmts = []
    engine = client.app_ref.state.engine
    listener = lambda conn, cur, stmt, *a: stmts.append(stmt)         # noqa: E731
    event.listen(engine, "before_cursor_execute", listener)
    try:
        client.get("/api/jobs", headers=user)
    finally:
        event.remove(engine, "before_cursor_execute", listener)
    assert len(stmts) <= 6, f"{len(stmts)} queries for {n_jobs} jobs"


# ---------------------------------------------------------------- security headers
def test_security_headers_and_caching(client, user):
    r = client.get("/")
    assert r.headers["X-Content-Type-Options"] == "nosniff" and r.headers["X-Frame-Options"] == "DENY"
    csp = r.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp and "'unsafe-inline'" not in csp.split("style-src")[0]
    assert "<script>" not in r.text and 'src="theme.js"' in r.text                      # no inline script -> CSP can forbid them
    api = client.get("/api/me", headers=user)
    assert api.headers["Cache-Control"] == "no-store" and "Content-Security-Policy" in api.headers
    assert client.get("/app.js").headers["Cache-Control"] == "no-cache"                  # UI files revalidate, never go stale
    assert "Content-Security-Policy" not in client.get("/docs").headers                  # Swagger UI needs its own inline script


def test_hsts_only_in_production():
    from fastapi.testclient import TestClient
    from jobpilot.config import Settings
    from jobpilot.main import create_app
    with TestClient(create_app(Settings(database_url="sqlite:///:memory:", secret_key="k", app_env="production"), connectors={})) as c:
        assert "max-age" in c.get("/api/health").headers["Strict-Transport-Security"]


# ---------------------------------------------------------------- connector list mapping (was zip-order dependent)
def test_connector_site_modes_map_by_name(client, user):
    client.app_ref.state.connectors["browser"] = SimpleNamespace(name="browser", supports=lambda url: None)
    assert client.put("/api/settings/automation", json={"modes": {"ashby": "auto", "lever": "off"}, "acknowledge_terms": True}, headers=user).status_code == 200
    modes = {s["id"]: s["mode"] for s in client.get("/api/connectors", headers=user).json()["sites"]}
    assert modes == {"greenhouse": "assist", "lever": "off", "ashby": "auto", "workable": "assist"}
    assert client.put("/api/settings/automation", json={"modes": {"greenhouse": "assist"}}, headers=user).status_code == 200
    assert {s["id"]: s["mode"] for s in client.get("/api/connectors", headers=user).json()["sites"]}["ashby"] == "auto"   # unchanged keys persist


def test_delete_account_removes_settings_and_searches(client, user):
    from jobpilot import models as M
    client.app_ref.state.connectors["browser"] = SimpleNamespace(name="browser", supports=lambda url: None)
    client.put("/api/settings/automation", json={"modes": {"lever": "auto"}, "acknowledge_terms": True}, headers=user)
    client.post("/api/searches", json={"name": "x", "query": "y"}, headers=user)
    assert client.delete("/api/account", headers=user).status_code == 204
    with client.app_ref.state.session_factory() as db:
        assert db.query(M.UserSetting).count() == 0 and db.query(M.SavedSearch).count() == 0


def test_second_user_cannot_see_first_users_settings(client, user):
    client.app_ref.state.connectors["browser"] = SimpleNamespace(name="browser", supports=lambda url: None)
    client.put("/api/settings/automation", json={"modes": {"lever": "auto"}, "acknowledge_terms": True}, headers=user)
    other = signup(client, "second@example.com")
    assert {s["id"]: s["mode"] for s in client.get("/api/connectors", headers=other).json()["sites"]}["lever"] == "assist"


def test_resume_parser_has_no_quadratic_blowup_on_hostile_input(client, auth):
    """A long run of word characters used to make the email regex O(n^2) - one upload could stall the server."""
    import time
    for payload in (b"a" * 1_000_100, b"word " * 200_000, b"x" * 100_000 + b"@"):
        t = time.time()
        r = client.post("/api/profile/parse-resume-file", headers=auth, files={"file": ("r.txt", payload)})
        assert r.status_code in (200, 413)
        assert time.time() - t < 5, "parser too slow on hostile input"
