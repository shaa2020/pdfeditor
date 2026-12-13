"""Entry point for serverless hosts (Vercel detects the ASGI `app` here)."""

from app.main import app  # noqa: F401
