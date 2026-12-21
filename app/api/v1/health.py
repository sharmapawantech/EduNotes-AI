"""Health, readiness, and liveness routes.

These are the only routes in the application that do not require
authentication — orchestration platforms (load balancers, Kubernetes
probes) must be able to call them anonymously.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.api.dependencies import get_manager
from app.config import Settings, get_settings
from app.database import get_database_manager
from app.schemas.health import ComponentHealth, HealthResponse, LivenessResponse, ReadinessResponse
from app.services import ServiceManager

__all__ = ["router"]

router = APIRouter(tags=["Health"])

# ApplicationSettings defines no version field (see app/config/settings.py);
# this is the Application Layer's own release identifier for Phase 2.7C.
API_VERSION = "2.7.0"


async def _component_healths(manager: ServiceManager) -> list[ComponentHealth]:
    """Aggregate database and every service's health into one list.

    Args:
        manager: The ready service manager.

    Returns:
        One :class:`~app.schemas.health.ComponentHealth` per checked
        subsystem.
    """
    components: list[ComponentHealth] = []

    database_manager = await get_database_manager()
    try:
        db_health = await database_manager.health_check()
        components.append(
            ComponentHealth(name="database", status=db_health.status.value, detail=db_health.detail)
        )
    except Exception as exc:  # noqa: BLE001 - health checks must never raise past this point
        components.append(ComponentHealth(name="database", status="unhealthy", detail=str(exc)))

    service_health = await manager.health_check_all()
    for name, status_result in service_health.items():
        components.append(
            ComponentHealth(name=name, status=status_result.state.value, detail=status_result.detail)
        )

    return components


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Aggregate health check",
    description="Reports the health of the database and every business service.",
)
async def health(
    manager: Annotated[ServiceManager, Depends(get_manager)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> HealthResponse:
    """Report aggregate application health.

    Args:
        manager: The ready service manager.
        settings: Application settings, for name/version/environment.

    Returns:
        The aggregate health across every subsystem.
    """
    components = await _component_healths(manager)
    overall = "healthy" if all(c.status == "healthy" for c in components) else "degraded"
    if any(c.status == "unhealthy" for c in components):
        overall = "unhealthy"
    return HealthResponse(
        status=overall,
        version=API_VERSION,
        environment=settings.application.environment,
        components=components,
    )


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    summary="Readiness probe",
    description="Whether the application is ready to accept traffic (database and all services reachable).",
)
async def ready(
    manager: Annotated[ServiceManager, Depends(get_manager)],
    response: Response,
) -> ReadinessResponse:
    """Report whether the application is ready to accept traffic.

    Args:
        manager: The ready service manager.

    Returns:
        The readiness state and the per-component detail behind it.
    """
    components = await _component_healths(manager)
    is_ready = all(c.status in ("healthy", "degraded") for c in components)
    if not is_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadinessResponse(ready=is_ready, components=components)


@router.get(
    "/live",
    response_model=LivenessResponse,
    summary="Liveness probe",
    description="Trivial signal that the process is running and can respond to requests.",
)
async def live() -> LivenessResponse:
    """Report that the process is alive.

    Returns:
        A trivial liveness signal.
    """
    return LivenessResponse()
