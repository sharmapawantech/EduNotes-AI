"""Application entrypoint — Phase 2.7C Application Layer.

Builds the single FastAPI application instance the whole backend is
served from. Run with::

    uvicorn app.main:app --host 0.0.0.0 --port 8000

This module performs no business logic: it only assembles pieces
already built elsewhere in :mod:`app.api` (lifecycle, middleware,
error handlers, routers) around a bare ``FastAPI()`` instance.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

from app.api.errors import register_exception_handlers
from app.api.lifecycle import lifespan
from app.api.middleware import register_middleware
from app.api.router import api_router, health_router
from app.config import get_settings

__all__ = ["app", "create_app"]


def _configure_logging(*, level_name: str, json_format: bool) -> None:
    """Configure the root logger once, at process start.

    Args:
        level_name: Logging level name from
            ``Settings.logging.level``.
        json_format: Whether to emit structured JSON log lines,
            from ``Settings.logging.json_format``.
    """
    fmt = (
        '{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}'
        if json_format
        else "%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    logging.basicConfig(level=getattr(logging, level_name.upper(), logging.INFO), format=fmt)


def create_app() -> FastAPI:
    """Construct and fully wire the FastAPI application.

    Order: logging -> app instance (with lifespan bound) -> custom
    OpenAPI schema -> middleware -> exception handlers -> routers.

    Returns:
        The ready-to-serve FastAPI application.
    """
    settings = get_settings()
    _configure_logging(level_name=settings.logging.level, json_format=settings.logging.json_format)

    docs_enabled = settings.application.environment != "production" or settings.application.debug
    application = FastAPI(
        title=settings.application.name,
        description=(
            "Application Layer (Phase 2.7C) for the video learning platform: video upload and "
            "processing, transcription, retrieval-augmented chat, quizzes, flashcards, spaced-repetition "
            "review, courses, and user accounts. Every route orchestrates the existing Business Service "
            "Layer; no business logic lives here."
        ),
        version="2.7.0",
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
        lifespan=lifespan,
    )

    register_middleware(application, settings=settings)
    register_exception_handlers(application)

    application.include_router(health_router)
    application.include_router(api_router, prefix=settings.application.api_prefix)

    def _custom_openapi() -> dict:
        """Build the OpenAPI schema once, adding bearer-auth security metadata.

        Returns:
            The (cached) OpenAPI schema dict.
        """
        if application.openapi_schema:
            return application.openapi_schema
        schema = get_openapi(
            title=application.title,
            version=application.version,
            description=application.description,
            routes=application.routes,
        )
        schema.setdefault("components", {}).setdefault("securitySchemes", {})["BearerAuth"] = {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
        }
        for path_item in schema.get("paths", {}).values():
            for operation in path_item.values():
                if isinstance(operation, dict) and "operationId" in operation:
                    operation.setdefault("security", [{"BearerAuth": []}])
        application.openapi_schema = schema
        return application.openapi_schema

    application.openapi = _custom_openapi  # type: ignore[method-assign]

    return application


app = create_app()
