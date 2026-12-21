"""Application startup/shutdown lifecycle.

Wires the ``lifespan`` context manager FastAPI uses to bring every
lower layer up in dependency order at process start, and tear every
layer down cleanly at process stop. No layer below the Application
Layer is modified here — this module only calls the public entry
points each layer already exposes (``get_database_manager``,
``get_service_manager``, ...).
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings
from app.database import Base, get_database_manager
from app.database.models import (  # noqa: F401 - registers metadata
    Artifact,
    ChatConversation,
    ChatMessage,
    Chunk,
    Course,
    Folder,
    Transcript,
    User,
    Video,
)
from app.gateways import get_gateway_manager
from app.services import get_service_manager

__all__ = ["lifespan"]

logger = logging.getLogger("app.api.lifecycle")


async def _startup() -> None:
    """Bring every lower layer online in dependency order.

    Order: configuration (already validated at import time via
    :func:`app.config.get_settings`) -> database connection and
    schema -> gateway manager -> every business service (which, in
    turn, resolves and initializes the repositories/storage/pipeline
    manager each one needs) -> dependency-graph verification.

    Raises:
        Exception: Any failure encountered while initializing a
            layer, so the process fails fast at startup rather than
            serving traffic against a half-initialized backend.
    """
    settings = get_settings()
    logger.info(
        "Starting %s (environment=%s)", settings.application.name, settings.application.environment
    )

    database_manager = await get_database_manager()
    connection = await database_manager.get_connection()
    async with connection.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("Database connected and schema verified.")

    # Constructs the gateway manager singleton up front so gateway
    # construction failures surface at startup rather than on first
    # request; individual gateways still initialize lazily on first
    # use, matching the Gateway Layer's documented lifecycle.
    await get_gateway_manager()

    service_manager = await get_service_manager()
    health = await service_manager.initialize_all(settings=settings)
    unhealthy = {name: status for name, status in health.items() if status.state.value == "unhealthy"}
    if unhealthy:
        logger.warning("Services reported unhealthy at startup: %s", unhealthy)
    else:
        logger.info("All %d services initialized.", len(health))

    # Background video jobs are process-local. Recover records left in
    # 'processing' by a prior process so owners can retry them explicitly.
    video_service = await service_manager.get_service("video")
    recovered = await video_service.recover_stuck_processing()
    if recovered:
        logger.warning(
            "Marked %d video(s) interrupted by a previous process as failed/retryable.",
            recovered,
        )

    logger.info("Startup complete.")


async def _shutdown() -> None:
    """Gracefully release every lower layer in reverse dependency order.

    Safe to call even if a given layer never finished initializing.
    """
    logger.info("Shutting down.")

    service_manager = await get_service_manager()
    await service_manager.shutdown()
    logger.info("Services shut down.")

    database_manager = await get_database_manager()
    await database_manager.shutdown()
    logger.info("Database connection closed.")

    logger.info("Shutdown complete.")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """FastAPI lifespan context manager running startup then shutdown.

    Args:
        app: The application instance this lifespan is bound to.

    Yields:
        Control back to FastAPI once startup has completed; runs
        shutdown when the application is exiting.
    """
    await _startup()
    try:
        yield
    finally:
        await _shutdown()
