"""Basic application-availability check (``GET /health``).

The endpoint is unauthenticated and reveals no internals (Security §5): the
response is the constant ``{"status": "ok"}`` and depends on no configuration,
environment or external dependency. It is not a readiness check.
"""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict


class HealthResponse(BaseModel):
    """Response body of ``GET /health``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["ok"]


async def get_health() -> HealthResponse:
    """Report that the API process is available."""
    return HealthResponse(status="ok")


def create_health_router() -> APIRouter:
    """Build a new router with the single ``GET /health`` route.

    ``include_router`` references the router instead of copying its routes, so a
    new router per application keeps every ``create_app()`` result independent.
    """
    router = APIRouter(tags=["health"])
    router.add_api_route(
        "/health", get_health, methods=["GET"], response_model=HealthResponse
    )
    return router
