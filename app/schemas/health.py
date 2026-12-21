"""Health-check response schemas."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel

__all__ = ["ComponentHealth", "HealthResponse", "LivenessResponse", "ReadinessResponse"]


class ComponentHealth(BaseModel):
    """Health of a single subsystem (a service, the database, ...)."""

    name: str
    status: str
    detail: Optional[str] = None


class HealthResponse(BaseModel):
    """Aggregate health across every subsystem."""

    status: str
    version: str
    environment: str
    components: list[ComponentHealth]


class LivenessResponse(BaseModel):
    """Trivial liveness signal — the process is running and can respond."""

    status: str = "alive"


class ReadinessResponse(BaseModel):
    """Whether the application is ready to accept traffic."""

    ready: bool
    components: list[ComponentHealth]
