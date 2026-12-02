"""API process composition root.

Builds the FastAPI application. Configuration, infrastructure adapters, module
services and routers are wired here as they are introduced (Architecture §4.6).

Run locally with the application factory:

    uv run uvicorn --factory app.main_api:create_app
"""

from fastapi import FastAPI

API_TITLE = "AI Engineering Lab API"


def create_app() -> FastAPI:
    """Create a new, independent FastAPI application instance."""
    return FastAPI(title=API_TITLE)
