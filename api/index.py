"""Vercel entry point: exposes the FastAPI app (UI and API) as one serverless function."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jobpilot.main import create_app  # noqa: E402

app = create_app()
