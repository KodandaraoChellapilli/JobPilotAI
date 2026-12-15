from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .agents.application import ManualConnector
from .api.routes import router
from .config import Settings
from .db import make_session_factory
from .llm import build_provider
from .services.ledger import LimitExceeded
from .services.ratelimit import RateLimiter
from .sources import build_sources

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


def create_app(settings: Settings | None = None, *, llm=None, sources=None, connectors=None) -> FastAPI:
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

    app = FastAPI(title="JobPilotAI", version=__version__, lifespan=lifespan,
                  description="AI job search & application agent with human approval gates")
    app.state.settings = settings
    app.state.engine, app.state.session_factory = make_session_factory(settings.database_url)
    app.state.llm = llm or build_provider(settings)
    app.state.sources = sources if sources is not None else build_sources(settings.job_sources)
    app.state.login_limiter = RateLimiter(max_events=8, window_seconds=300)       # failed logins per email
    app.state.register_limiter = RateLimiter(max_events=20, window_seconds=3600)  # sign-ups per client IP
    app.state.connectors = connectors or {"manual": ManualConnector()}

    @app.exception_handler(LimitExceeded)
    async def _limit(_: Request, exc: LimitExceeded):
        return JSONResponse({"detail": str(exc)}, status_code=402)

    app.include_router(router)
    if WEB_DIR.exists():
        app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app


def __getattr__(name: str):  # `uvicorn jobpilot.main:app` builds the app lazily
    if name == "app":
        global app
        app = create_app()
        return app
    raise AttributeError(name)
