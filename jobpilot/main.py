from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .connectors import build_connectors
from .api.routes import router
from .api.routes_pro import pro
from .services.billing import Billing
from .config import Settings
from .db import make_session_factory
from .llm import build_provider
from .services.ledger import LimitExceeded
from .services.ratelimit import RateLimiter
from .sources import build_sources

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


def create_app(settings: Settings | None = None, *, llm=None, sources=None, connectors=None, billing=None) -> FastAPI:
    """App factory - tests and alternative deployments inject their own settings/LLM/sources/connectors."""
    settings = settings or Settings.from_env()
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = None
        if settings.saved_search_interval_minutes > 0:
            from .scheduler import loop
            task = asyncio.create_task(loop(app, settings.saved_search_interval_minutes))
        yield
        if task:
            task.cancel()
        for c in app.state.connectors.values():
            if hasattr(c, "shutdown"):
                c.shutdown()

    app = FastAPI(title="JobPilotAI", version=__version__, lifespan=lifespan,
                  description="AI job search & application agent with human approval gates")
    app.state.settings = settings
    app.state.engine, app.state.session_factory = make_session_factory(settings.database_url)
    app.state.llm = llm or build_provider(settings)
    app.state.sources = sources if sources is not None else build_sources(settings.job_sources, settings)
    app.state.login_limiter = RateLimiter(max_events=8, window_seconds=300)       # failed logins per email
    app.state.register_limiter = RateLimiter(max_events=20, window_seconds=3600)  # sign-ups per client IP
    app.state.connectors = connectors if connectors is not None else build_connectors(settings)
    app.state.billing = billing or Billing(settings)
    _migrate_legacy_plans(app.state.engine)

    @app.exception_handler(LimitExceeded)
    async def _limit(_: Request, exc: LimitExceeded):
        return JSONResponse({"detail": str(exc)}, status_code=402)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        resp = await call_next(request)
        h, path = resp.headers, request.url.path
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Referrer-Policy", "no-referrer")
        if path.startswith("/api"):
            h["Cache-Control"] = "no-store"          # responses hold private data
        else:
            h["Cache-Control"] = "no-cache"          # always revalidate UI files so app.js/index.html never go out of sync
        if not path.startswith(("/docs", "/redoc", "/openapi.json")):   # Swagger UI needs inline scripts
            h.setdefault("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
        if settings.app_env == "production":
            h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return resp

    app.include_router(router)
    app.include_router(pro)
    if WEB_DIR.exists():
        app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app


def _migrate_legacy_plans(engine) -> None:
    """Plans were renamed (accelerator -> professional, max -> premium); rewrite stored values once."""
    from sqlalchemy import text
    from .config import LEGACY_PLANS
    with engine.begin() as conn:
        for old, new in LEGACY_PLANS.items():
            conn.execute(text("UPDATE users SET plan = :n WHERE plan = :o"), {"n": new, "o": old})


def __getattr__(name: str):  # `uvicorn jobpilot.main:app` builds the app lazily
    if name == "app":
        global app
        app = create_app()
        return app
    raise AttributeError(name)
