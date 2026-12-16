"""Runtime configuration, read from environment variables (see .env.example)."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field

# Subscription plans -> monthly limits (README sections 4-5). Initial values for testing; tune from real AI cost data.
# No plan is unlimited. Billing/payment integration is not implemented yet (see docs/ARCHITECTURE.md).
# Monthly feature allowances per plan (enforced on the server: see services/ledger.py).
# `daily_applications` is a per-day cap on prepared applications.
PLANS: dict[str, dict[str, int]] = {
    "free":         {"applications_prepared": 5,   "llm_calls": 100,   "ats_checks": 5,    "mock_interviews": 5,    "career_agent_runs": 2,   "exports": 5,    "linkedin_tools": 2,   "daily_applications": 3},
    "starter":      {"applications_prepared": 40,  "llm_calls": 1000,  "ats_checks": 40,   "mock_interviews": 40,   "career_agent_runs": 15,  "exports": 60,   "linkedin_tools": 10,  "daily_applications": 10},
    "professional": {"applications_prepared": 120, "llm_calls": 3500,  "ats_checks": 200,  "mock_interviews": 200,  "career_agent_runs": 60,  "exports": 300,  "linkedin_tools": 40,  "daily_applications": 25},
    "premium":      {"applications_prepared": 400, "llm_calls": 10000, "ats_checks": 1000, "mock_interviews": 1000, "career_agent_runs": 300, "exports": 1500, "linkedin_tools": 200, "daily_applications": 60},
}
PLAN_LABELS = {"free": "Free", "starter": "Starter", "professional": "Professional", "premium": "Premium"}
LEGACY_PLANS = {"accelerator": "professional", "max": "premium"}   # names used before the plan rename


def _load_dotenv(path: str = ".env") -> None:
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.split("#", 1)[0].strip()
            if "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def _persisted_dev_secret(fresh: str, path: str = ".jobpilot_secret") -> str:
    """Dev convenience: keep the generated key in a git-ignored file so restarts don't log everyone out."""
    try:
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                saved = fh.read().strip()
            if len(saved) >= 32:
                return saved
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(fresh)
        return fresh
    except OSError:
        return fresh


def normalize_db_url(url: str) -> str:
    """Hosts hand out postgres:// or postgresql:// URLs; SQLAlchemy needs to be told to use psycopg 3."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@dataclass
class Settings:
    app_env: str = "development"
    database_url: str = "sqlite:///./jobpilot.db"
    secret_key: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    llm_provider: str = "auto"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"
    job_sources: tuple[str, ...] = ("sample",)
    token_ttl_seconds: int = 60 * 60 * 12
    high_match_threshold: int = 75
    saved_search_interval_minutes: int = 0   # 0 = scheduler off
    browser_headless: bool = False           # assist mode needs a visible browser; set true on servers (auto mode only)
    browser_channel: str = ""                # "chrome" / "msedge" to use an installed browser instead of bundled Chromium
    connector_extra_hosts: tuple[str, ...] = ()  # dev/test only: local replicas of ATS pages, e.g. 127.0.0.1
    # --- job providers (all optional; see README "Integrations needing credentials")
    greenhouse_boards: tuple[str, ...] = ()      # board tokens, e.g. "stripe,airbnb"
    lever_companies: tuple[str, ...] = ()        # lever site names
    adzuna_app_id: str = ""
    adzuna_app_key: str = ""
    adzuna_country: str = "us"
    # --- billing (Stripe). Without keys the billing endpoints answer 503 and the app runs on the free plan.
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_prices: dict = field(default_factory=dict)   # plan -> Stripe Price id
    public_url: str = "http://localhost:8000"
    serverless: bool = False       # Vercel: no work survives the response, only /tmp is writable

    @classmethod
    def from_env(cls) -> "Settings":
        _load_dotenv()
        e = os.environ.get
        serverless = bool(e("VERCEL"))
        app_env = e("APP_ENV", "production" if serverless else "development")
        # without a hosted database, serverless falls back to throwaway storage (the UI says so)
        db_url = e("DATABASE_URL") or e("POSTGRES_URL") or ("sqlite:////tmp/jobpilot.db" if serverless else "sqlite:///./jobpilot.db")
        s = cls(
            app_env=app_env,
            serverless=serverless,
            database_url=normalize_db_url(db_url),
            llm_provider=e("LLM_PROVIDER", "auto"),
            anthropic_api_key=e("ANTHROPIC_API_KEY", ""),
            anthropic_model=e("ANTHROPIC_MODEL", "claude-sonnet-5-5"),
            # production defaults to real, keyless feeds; development defaults to the offline sample data
            job_sources=tuple(x.strip() for x in e("JOB_SOURCES", "remotive,arbeitnow" if app_env == "production" else "sample").split(",") if x.strip()),
            saved_search_interval_minutes=int(e("SAVED_SEARCH_INTERVAL_MINUTES", "0") or 0),
            browser_headless=e("BROWSER_HEADLESS", "false").lower() in ("1", "true", "yes"),
            browser_channel=e("BROWSER_CHANNEL", ""),
            connector_extra_hosts=tuple(x.strip().lower() for x in e("CONNECTOR_EXTRA_HOSTS", "").split(",") if x.strip()),
            greenhouse_boards=tuple(x.strip() for x in e("GREENHOUSE_BOARDS", "").split(",") if x.strip()),
            lever_companies=tuple(x.strip() for x in e("LEVER_COMPANIES", "").split(",") if x.strip()),
            adzuna_app_id=e("ADZUNA_APP_ID", ""), adzuna_app_key=e("ADZUNA_APP_KEY", ""), adzuna_country=e("ADZUNA_COUNTRY", "us"),
            stripe_secret_key=e("STRIPE_SECRET_KEY", ""), stripe_webhook_secret=e("STRIPE_WEBHOOK_SECRET", ""),
            stripe_prices={p: e(f"STRIPE_PRICE_{p.upper()}", "") for p in ("starter", "professional", "premium") if e(f"STRIPE_PRICE_{p.upper()}", "")},
            public_url=e("PUBLIC_URL", f"https://{e('VERCEL_PROJECT_PRODUCTION_URL')}" if e("VERCEL_PROJECT_PRODUCTION_URL") else "http://localhost:8000").rstrip("/"),
        )
        if e("SECRET_KEY"):
            s.secret_key = e("SECRET_KEY")  # type: ignore[assignment]
        elif s.app_env == "production":
            raise RuntimeError("SECRET_KEY must be set in production")
        elif not s.database_url.endswith(":memory:"):
            s.secret_key = _persisted_dev_secret(s.secret_key)
        return s
