from fastapi.testclient import TestClient

from jobpilot.agents.discovery import _clip
from jobpilot.config import Settings, normalize_db_url
from jobpilot.main import create_app
from jobpilot.sources import RawJob

from .conftest import PROFILE, signup


def test_hosted_database_urls_use_psycopg3():
    assert normalize_db_url("postgres://u:p@h/db?sslmode=require") == "postgresql+psycopg://u:p@h/db?sslmode=require"
    assert normalize_db_url("postgresql://h/db") == "postgresql+psycopg://h/db"
    assert normalize_db_url("sqlite:///./x.db") == "sqlite:///./x.db"


def test_vercel_environment_is_production_and_requires_a_secret(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    for k in ("APP_ENV", "DATABASE_URL", "POSTGRES_URL", "JOB_SOURCES", "SECRET_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr("jobpilot.config._load_dotenv", lambda *a: None)
    try:
        Settings.from_env()
        raise AssertionError("a random per-instance key would log people out constantly")
    except RuntimeError:
        pass
    monkeypatch.setenv("SECRET_KEY", "s" * 40)
    s = Settings.from_env()
    assert s.serverless and s.app_env == "production" and s.database_url == "sqlite:////tmp/jobpilot.db" and s.job_sources == ("remotive", "arbeitnow")
    monkeypatch.setenv("POSTGRES_URL", "postgres://u@h/db")
    assert Settings.from_env().database_url.startswith("postgresql+psycopg://")


def test_serverless_runs_agents_before_responding():
    app = create_app(Settings(database_url="sqlite:///:memory:", secret_key="t", serverless=True), connectors={})
    with TestClient(app) as c:
        h = signup(c)
        c.put("/api/profile", json=PROFILE, headers=h)
        for url in ("/api/career/agent/run", "/api/workflows"):
            r = c.post(url, json={"query": "data"}, headers=h)
            assert r.status_code == 202 and r.json()["status"] == "completed", r.json()     # done, not merely queued
        assert c.get("/api/storage").json() == {"temporary": True}


def test_overlong_feed_values_are_clipped_for_postgres():
    raw = _clip(RawJob("s", "i" * 999, "t" * 999, "c" * 999, "d" * 999, "l" * 999, "u" * 999))
    assert (len(raw.external_id), len(raw.title), len(raw.company), len(raw.location), len(raw.url), len(raw.description)) == (200, 300, 200, 200, 500, 999)
