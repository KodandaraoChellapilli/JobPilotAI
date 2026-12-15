"""Pure-logic tests (no browser) + real-browser tests against local ATS replicas."""
from types import SimpleNamespace

import pytest

from jobpilot.agents.application import ManualInterruption
from jobpilot.connectors.ats import application_url, detect_ats, unsupported_reason
from jobpilot.connectors.fields import choose_option, classify, resolve

PAYLOAD = {
    "contact": {"name": "Jane Q Doe", "email": "jane@example.com", "phone": "555-111-2222"},
    "answers": {"work_authorization": "Authorized to work in the US", "sponsorship": "No", "salary_expectation": "Minimum 120,000",
                "availability": "2 weeks", "years_experience": "5", "why_company": "Great mission."},
    "extras": {"linkedin": "https://linkedin.com/in/jane", "city": "Chicago"},
    "resume_text": "# Jane Doe\n\n## Skills\nPython, SQL\n", "cover_letter": "Dear team,\nI am excited.", "mode": "auto", "application_id": 1,
}


# ---------------------------------------------------------------- site detection / allow-list
def test_detects_supported_sites_and_rejects_lookalikes():
    assert detect_ats("https://boards.greenhouse.io/acme/jobs/1") == "greenhouse"
    assert detect_ats("https://job-boards.greenhouse.io/acme/jobs/1") == "greenhouse"
    assert detect_ats("https://jobs.lever.co/acme/abc") == "lever"
    assert detect_ats("https://jobs.ashbyhq.com/acme/abc") == "ashby"
    assert detect_ats("https://apply.workable.com/acme/j/ABC/") == "workable"
    for bad in ("https://greenhouse.io.evil.com/x", "https://evilgreenhouse.io/x", "http://boards.greenhouse.io/x",
                "https://example.com/jobs/1", "javascript:alert(1)", "file:///etc/passwd", "", "https://myco.myworkdayjobs.com/x"):
        assert detect_ats(bad) is None, bad


def test_local_replicas_only_with_explicit_extra_hosts():
    assert detect_ats("http://127.0.0.1:9/lever/jobs/1") is None
    assert detect_ats("http://127.0.0.1:9/lever/jobs/1", ("127.0.0.1",)) == "lever"
    assert detect_ats("http://127.0.0.1:9/whatever", ("127.0.0.1",)) == "generic"


def test_application_urls():
    assert application_url("lever", "https://jobs.lever.co/acme/abc") == "https://jobs.lever.co/acme/abc/apply"
    assert application_url("lever", "https://jobs.lever.co/acme/abc/apply") == "https://jobs.lever.co/acme/abc/apply"
    assert application_url("ashby", "https://jobs.ashbyhq.com/acme/abc").endswith("/application")
    assert application_url("greenhouse", "https://boards.greenhouse.io/acme/jobs/1") == "https://boards.greenhouse.io/acme/jobs/1"


def test_unsupported_sites_explain_why():
    assert "account" in unsupported_reason("https://acme.myworkdayjobs.com/en/x")
    assert "forbids" in unsupported_reason("https://www.linkedin.com/jobs/view/1")
    assert unsupported_reason("https://example.com") is None


# ---------------------------------------------------------------- field mapping
@pytest.mark.parametrize("label,key", [
    ("First Name *", "first_name"), ("Last name", "last_name"), ("Full name", "full_name"), ("Email address", "email"),
    ("Mobile phone", "phone"), ("LinkedIn URL", "linkedin"), ("Portfolio / website", "website"), ("Resume/CV", "resume"),
    ("Cover letter", "cover_letter"), ("Are you legally authorized to work in the US?", "authorization"),
    ("Will you require visa sponsorship?", "sponsorship"), ("Salary expectations", "salary"), ("Earliest start date", "availability"),
    ("How many years of experience do you have?", "years_experience"), ("Why do you want to work here?", "why_company"),
    ("Gender", "eeo"), ("Veteran status", "eeo"), ("Disability status", "eeo"), ("I agree to the privacy policy", "consent"),
    ("Current location", "location"), ("Favourite colour", None),
])
def test_classify(label, key):
    assert classify({"label": label}) == key


def test_classify_falls_back_to_name_attribute():
    assert classify({"label": "", "name": "first_name"}) == "first_name"
    assert classify({"label": "", "name": "cards[abc][field0]"}) is None


def test_resolve_uses_only_approved_data():
    assert resolve("first_name", PAYLOAD) == "Jane" and resolve("last_name", PAYLOAD) == "Q Doe"
    assert resolve("authorization", PAYLOAD) == "Yes"
    assert resolve("linkedin", PAYLOAD) == "https://linkedin.com/in/jane" and resolve("website", PAYLOAD) is None
    assert resolve("salary", {"answers": {}}) is None                                        # nothing invented
    assert resolve("authorization", {"answers": {"work_authorization": "Need H-1B sponsorship, not authorized"}}) == "No"
    assert resolve("authorization", {"answers": {"work_authorization": "It's complicated"}}) is None   # ambiguous legal answer -> ask the user


def test_choose_option():
    assert choose_option("authorization", "Yes", ["Select...", "Yes", "No"]) == 1
    assert choose_option("sponsorship", "No", ["Yes", "No, I do not"]) == 1
    assert choose_option("eeo", "", ["Male", "Female", "Decline to self-identify"]) == 2
    assert choose_option("eeo", "", ["Male", "Female"]) is None                              # never picks a demographic answer
    assert choose_option("availability", "2 weeks", ["Immediately", "2 weeks", "1 month"]) == 1


# ---------------------------------------------------------------- real browser vs local replicas
def _browser_channel():
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        for ch in (None, "chrome", "msedge"):
            try:
                kw = {"headless": True, **({"channel": ch} if ch else {})}
                pw.chromium.launch(**kw).close()
                return ch or ""
            except Exception:  # noqa: BLE001
                continue
    pytest.skip("no usable Chromium/Chrome/Edge for browser tests")


@pytest.fixture(scope="module")
def ats():
    from .ats_fixtures import start_server
    srv, state, base = start_server()
    yield state, base
    srv.shutdown()


@pytest.fixture(scope="module")
def channel():
    return _browser_channel()


@pytest.fixture(scope="module")
def conn(channel):
    from jobpilot.connectors.browser import BrowserConnector
    c = BrowserConnector(headless=True, channel=channel or None, extra_hosts=("127.0.0.1",), confirm_wait_ms=6000)
    yield c
    c.shutdown()


def job(base, path, id_=1):
    return SimpleNamespace(id=id_, url=f"{base}{path}")


def test_auto_submit_fills_everything_truthfully_and_confirms(conn, ats):
    state, base = ats
    n = len(state.submissions)
    res = conn.submit(job(base, "/greenhouse/jobs/1"), {**PAYLOAD, "application_id": 11})
    assert res.confirmed and "GH-TEST-12345" in res.reference
    sub = state.submissions[n]
    assert (sub["first_name"], sub["last_name"], sub["email"], sub["phone"]) == ("Jane", "Q Doe", "jane@example.com", "555-111-2222")
    assert sub["auth"] == "Yes" and sub["sponsor"] == "No" and sub["salary"] == "Minimum 120,000"
    assert sub["linkedin"] == "https://linkedin.com/in/jane" and "I am excited" in sub["cover_letter"]
    assert sub["resume"]["filename"].endswith(".pdf") and sub["resume"]["magic"] == "%PDF" and sub["resume"]["size"] > 500   # a real PDF
    assert sub["gender"] == "Decline to self-identify"                                                               # never a demographic answer


def test_missing_required_answer_blocks_auto_and_nothing_is_sent(conn, ats):
    state, base = ats
    n = len(state.submissions)
    p = {**PAYLOAD, "application_id": 12, "answers": {k: v for k, v in PAYLOAD["answers"].items() if k != "work_authorization"}}
    with pytest.raises(ManualInterruption, match="authorized"):
        conn.submit(job(base, "/greenhouse/jobs/1"), p)
    assert len(state.submissions) == n


def test_consent_checkbox_is_never_ticked_for_the_user(conn, ats):
    state, base = ats
    n = len(state.submissions)
    with pytest.raises(ManualInterruption, match="personal data"):
        conn.submit(job(base, "/lever/jobs/1"), {**PAYLOAD, "application_id": 13})
    assert len(state.submissions) == n


def test_lever_full_name_field_and_posting_url_rewrite(conn, ats):
    state, base = ats
    n = len(state.submissions)
    res = conn.submit(job(base, "/lever/jobs/2"), {**PAYLOAD, "application_id": 14})   # posting URL -> /apply added automatically
    assert res.confirmed and state.submissions[n]["name"] == "Jane Q Doe" and state.submissions[n]["site"] == "lever"


def test_captcha_is_never_bypassed_in_auto_mode(conn, ats):
    state, base = ats
    n = len(state.submissions)
    with pytest.raises(ManualInterruption, match="CAPTCHA"):
        conn.submit(job(base, "/ashby/jobs/1"), {**PAYLOAD, "application_id": 15})
    assert len(state.submissions) == n


def test_site_without_confirmation_is_not_marked_submitted(conn, ats):
    state, base = ats
    res = conn.submit(job(base, "/workable/jobs/1"), {**PAYLOAD, "application_id": 16})
    assert not res.confirmed and "never showed a confirmation" in res.message


def test_site_validation_error_is_reported(conn, ats):
    _, base = ats
    res = conn.submit(job(base, "/greenhouse/jobs/3"), {**PAYLOAD, "application_id": 17})
    assert not res.confirmed and "Email is invalid" in res.message


def test_sign_in_wall_hands_over_to_user(conn, ats):
    _, base = ats
    with pytest.raises(ManualInterruption):
        conn.submit(job(base, "/lever/jobs/9"), {**PAYLOAD, "application_id": 18})


def test_unsupported_site_never_launches_a_browser():
    from jobpilot.connectors.browser import BrowserConnector
    fresh = BrowserConnector(headless=True)
    with pytest.raises(ManualInterruption, match="account"):
        fresh.submit(SimpleNamespace(id=1, url="https://acme.myworkdayjobs.com/en/job/1"), PAYLOAD)
    assert fresh._worker._thread is None          # allow-list check happens before any browser starts


def test_assist_mode_fills_but_does_not_submit_then_verifies_after_user_clicks(conn, ats):
    state, base = ats
    n = len(state.submissions)
    p = {**PAYLOAD, "mode": "assist", "application_id": 19}
    res = conn.submit(job(base, "/greenhouse/jobs/1", 19), p)
    assert not res.confirmed and "click Submit" in res.message and len(state.submissions) == n      # nothing sent
    pending = conn.verify(job(base, "/greenhouse/jobs/1", 19), 19)
    assert not pending.confirmed and "No confirmation" in pending.message
    conn._worker.call(lambda w: w.sessions["19"].click("button[type=submit]"), 20)                    # the HUMAN clicks Submit
    done = conn.verify(job(base, "/greenhouse/jobs/1", 19), 19)
    assert done.confirmed and "GH-TEST-12345" in done.reference and len(state.submissions) == n + 1


def test_assist_mode_lists_what_the_user_still_needs_to_do(conn, ats):
    _, base = ats
    p = {**PAYLOAD, "mode": "assist", "application_id": 20, "answers": {}}
    res = conn.submit(job(base, "/ashby/jobs/1", 20), p)
    assert "answer:" in res.message and "CAPTCHA" in res.message


def test_verify_unknown_session(conn):
    assert "closed" in conn.verify(SimpleNamespace(id=1, url=""), 999).message


# ---------------------------------------------------------------- end to end through the API
def _api_setup(client, user, base, path):
    r = client.put("/api/profile", json={"work_authorization": "Authorized to work in the US", "requires_sponsorship": False,
                                         "salary_min": 120000, "answers": {"availability": "2 weeks", "linkedin": "https://linkedin.com/in/jane"}}, headers=user)
    assert r.status_code == 200
    j = client.post("/api/jobs/import", headers=user, json={"title": "Data Engineer", "company": "Fixture Co", "url": f"{base}{path}",
                    "description": "Requirements:\n- Python, SQL, Airflow\nRemote role with a great team and clear goals."}).json()
    app = client.post(f"/api/jobs/{j['id']}/prepare", headers=user).json()
    assert app["status"] == "awaiting_approval", app
    client.post(f"/api/applications/{app['id']}/approve", headers=user)
    return app


@pytest.fixture
def browser_client(client, conn):
    client.app_ref.state.connectors["browser"] = conn
    return client


def test_api_auto_mode_requires_acknowledgement_and_submits_with_proof(browser_client, user, ats):
    state, base = ats
    c = browser_client
    assert c.put("/api/settings/automation", json={"modes": {"lever": "auto"}}, headers=user).status_code == 400          # no acknowledgement
    assert c.put("/api/settings/automation", json={"modes": {"nope": "auto", "lever": "sometimes"}, "acknowledge_terms": True}, headers=user).status_code == 400
    assert c.put("/api/settings/automation", json={"modes": {"lever": "auto"}, "acknowledge_terms": True}, headers=user).status_code == 200
    app = _api_setup(c, user, base, "/lever/jobs/2")
    n = len(state.submissions)
    r = c.post(f"/api/applications/{app['id']}/submit", headers=user).json()                                             # connector=auto -> browser (auto mode)
    assert r["status"] == "submitted" and "GH-TEST-12345" in r["confirmation_ref"] and len(state.submissions) == n + 1
    assert state.submissions[n]["name"] == "Vinny Test" and state.submissions[n]["email"] == "vinny@example.com"
    actions = [a["action"] for a in c.get("/api/audit", headers=user).json()]
    assert "automation_settings_changed" in actions and "submission_attempted" in actions


def test_api_default_is_assist_and_verify_flow(browser_client, user, ats):
    state, base = ats
    c = browser_client
    app = _api_setup(c, user, base, "/greenhouse/jobs/1")
    n = len(state.submissions)
    r = c.post(f"/api/applications/{app['id']}/submit", headers=user).json()
    assert r["status"] == "needs_verification" and len(state.submissions) == n                                          # default: filled, not sent
    assert c.post(f"/api/applications/{app['id']}/verify", headers=user).json()["status"] == "needs_verification"
    c.app_ref.state.connectors["browser"]._worker.call(lambda w: w.sessions[str(app["id"])].click("button[type=submit]"), 20)
    v = c.post(f"/api/applications/{app['id']}/verify", headers=user).json()
    assert v["status"] == "submitted" and v["confirmation_ref"]


def test_api_off_mode_falls_back_to_manual(browser_client, user, ats):
    state, base = ats
    c = browser_client
    c.put("/api/settings/automation", json={"modes": {"greenhouse": "off"}}, headers=user)
    app = _api_setup(c, user, base, "/greenhouse/jobs/1")
    n = len(state.submissions)
    assert c.post(f"/api/applications/{app['id']}/submit", headers=user).json()["status"] == "needs_verification"
    assert c.post(f"/api/applications/{app['id']}/submit?connector=browser", headers=user).status_code == 400          # explicit request refused too
    assert len(state.submissions) == n


def test_api_captcha_becomes_needs_manual(browser_client, user, ats):
    _, base = ats
    c = browser_client
    c.put("/api/settings/automation", json={"modes": {"ashby": "auto"}, "acknowledge_terms": True}, headers=user)
    app = _api_setup(c, user, base, "/ashby/jobs/1")
    r = c.post(f"/api/applications/{app['id']}/submit", headers=user).json()
    assert r["status"] == "needs_manual" and any("CAPTCHA" in t.get("reason", "") for t in r["timeline"])


def test_api_unsupported_job_url_uses_manual(browser_client, user):
    from .test_workflow import prepare
    app = prepare(browser_client, user)                       # sample jobs point at example.com
    browser_client.post(f"/api/applications/{app['id']}/approve", headers=user)
    assert browser_client.post(f"/api/applications/{app['id']}/submit", headers=user).json()["status"] == "needs_verification"


def test_connectors_endpoint_and_settings_default(client, user):
    r = client.get("/api/connectors", headers=user).json()
    assert {s["id"]: s["mode"] for s in r["sites"]} == {"greenhouse": "assist", "lever": "assist", "ashby": "assist", "workable": "assist"}
    assert any(c["name"] == "manual" for c in r["connectors"])


def test_auto_mode_unavailable_without_browser_connector(client, user):
    assert client.put("/api/settings/automation", json={"modes": {"lever": "auto"}, "acknowledge_terms": True}, headers=user).status_code == 400
    assert client.post("/api/applications/1/submit?connector=browser", headers=user).status_code in (400, 404)


def test_connector_survives_shutdown_and_is_reusable(channel, ats):
    """Regression: after shutdown() the next call used to queue onto a dead thread and wait out the full timeout."""
    import time
    from jobpilot.connectors.browser import BrowserConnector
    state, base = ats
    c = BrowserConnector(headless=True, channel=channel or None, extra_hosts=("127.0.0.1",), call_timeout=40, confirm_wait_ms=6000)
    try:
        n = len(state.submissions)
        assert c.submit(job(base, "/lever/jobs/2"), {**PAYLOAD, "application_id": 31}).confirmed
        c.shutdown()
        t0 = time.time()
        assert c.submit(job(base, "/lever/jobs/2"), {**PAYLOAD, "application_id": 32}).confirmed      # worker restarted transparently
        assert time.time() - t0 < 35 and len(state.submissions) == n + 2
    finally:
        c.shutdown()
