"""Process-level HTTP endpoints that belong to no domain module."""

from app.api.health import HealthResponse, create_health_router

__all__ = ["HealthResponse", "create_health_router"]
