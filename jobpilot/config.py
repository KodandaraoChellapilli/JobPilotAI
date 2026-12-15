"""Runtime configuration, read from environment variables (see .env.example)."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field

# Subscription plans -> monthly limits (README sections 4-5). Initial values for testing; tune from real AI cost data.
# No plan is unlimited. Billing/payment integration is not implemented yet (see docs/ARCHITECTURE.md).
PLANS: dict[str, dict[str, int]] = {
    "free": {"applications_prepared": 5, "llm_calls": 100},
    "starter": {"applications_prepared": 40, "llm_calls": 1000},
    "accelerator": {"applications_prepared": 120, "llm_calls": 3500},
    "max": {"applications_prepared": 400, "llm_calls": 10000},
}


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

    @classmethod
    def from_env(cls) -> "Settings":
        _load_dotenv()
        e = os.environ.get
        s = cls(
            app_env=e("APP_ENV", "development"),
            database_url=e("DATABASE_URL", "sqlite:///./jobpilot.db"),
            llm_provider=e("LLM_PROVIDER", "auto"),
            anthropic_api_key=e("ANTHROPIC_API_KEY", ""),
            anthropic_model=e("ANTHROPIC_MODEL", "claude-sonnet-5-5"),
            job_sources=tuple(x.strip() for x in e("JOB_SOURCES", "sample").split(",") if x.strip()),
            saved_search_interval_minutes=int(e("SAVED_SEARCH_INTERVAL_MINUTES", "0") or 0),
            browser_headless=e("BROWSER_HEADLESS", "false").lower() in ("1", "true", "yes"),
            browser_channel=e("BROWSER_CHANNEL", ""),
            connector_extra_hosts=tuple(x.strip().lower() for x in e("CONNECTOR_EXTRA_HOSTS", "").split(",") if x.strip()),
        )
        if e("SECRET_KEY"):
            s.secret_key = e("SECRET_KEY")  # type: ignore[assignment]
        elif s.app_env == "production":
            raise RuntimeError("SECRET_KEY must be set in production")
        elif not s.database_url.endswith(":memory:"):
            s.secret_key = _persisted_dev_secret(s.secret_key)
        return s
