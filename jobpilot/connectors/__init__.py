"""Submission connectors. `manual` is always available; `browser` needs `pip install playwright`."""
from __future__ import annotations

from ..agents.application import ManualConnector


def playwright_available() -> bool:
    try:
        import playwright  # noqa: F401
        return True
    except ImportError:
        return False


def build_connectors(settings) -> dict:
    conns: dict = {"manual": ManualConnector()}
    if playwright_available():
        from .browser import BrowserConnector
        conns["browser"] = BrowserConnector(headless=settings.browser_headless, channel=settings.browser_channel or None,
                                            extra_hosts=settings.connector_extra_hosts)
    return conns
