import pytest
from fastapi.testclient import TestClient

from jobpilot.agents.application import ManualInterruption, SubmissionResult
from jobpilot.config import Settings
from jobpilot.main import create_app
from jobpilot.sources import REGISTRY

PROFILE = {
    "full_name": "Vinny Test", "email": "vinny@example.com", "phone": "555-123-4567",
    "headline": "Data Engineer",
    "skills": ["Python", "SQL", "Airflow", "Snowflake", "AWS", "Docker", "Spark"],
    "experience": [
        {"title": "Data Engineer", "company": "Acme Corp", "start": "2020-01", "end": "Present",
         "bullets": ["Built Airflow pipelines loading Snowflake from AWS S3", "Wrote Python and SQL transformations for finance reporting",
                     "Organised the team offsite"]},
        {"title": "Analyst", "company": "Beta LLC", "start": "2018-01", "end": "2019-12", "bullets": ["Built Excel reports for managers"]},
    ],
    "education": ["BSc Computer Science, State University"], "certifications": ["AWS Certified Cloud Practitioner"],
    "target_titles": ["Data Engineer"], "locations": ["Chicago"], "remote_preference": "remote", "salary_min": 120000,
}


class FakeConnector:
    """Simulates an employer integration that returns a real confirmation id."""
    name = "fake"
    mode = "confirm"

    def submit(self, job, payload):
        if self.mode == "captcha":
            raise ManualInterruption("CAPTCHA required")
        if self.mode == "error":
            raise RuntimeError("timeout")
        if self.mode == "unconfirmed":
            return SubmissionResult(False, "", "clicked submit, no confirmation page")
        return SubmissionResult(True, "CONF-123", "ok")


@pytest.fixture
def fake_connector():
    return FakeConnector()


@pytest.fixture
def client(fake_connector):
    from jobpilot.agents.application import ManualConnector
    app = create_app(Settings(database_url="sqlite:///:memory:", secret_key="test"),
                     connectors={"manual": ManualConnector(), "fake": fake_connector})
    with TestClient(app) as c:
        c.app_ref = app
        yield c


def signup(client, email="a@example.com"):
    r = client.post("/api/auth/register", json={"email": email, "password": "password123"})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture
def auth(client):
    return signup(client)


@pytest.fixture
def user(client, auth):
    """A signed-in user with a complete profile."""
    r = client.put("/api/profile", json={**PROFILE, "work_authorization": "Authorized to work in the US",
                                         "requires_sponsorship": False, "answers": {"availability": "2 weeks notice"}}, headers=auth)
    assert r.status_code == 200, r.text
    return auth


# Run the whole suite against a real Postgres (what hosted deployments use):
#   TEST_DATABASE_URL=postgresql://user@host/db pytest
@pytest.fixture(autouse=True)
def _postgres(monkeypatch):
    import os
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        yield
        return
    from sqlalchemy import create_engine, text

    import jobpilot.main
    from jobpilot.config import normalize_db_url
    real, url = jobpilot.main.make_session_factory, normalize_db_url(url)
    admin = create_engine(url)
    with admin.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    admin.dispose()
    monkeypatch.setattr(jobpilot.main, "make_session_factory", lambda u: real(url if ":memory:" in u else u))
    yield
