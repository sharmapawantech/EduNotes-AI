"""Global exception handling for the Application Layer.

Maps every exception the Business Service Layer can raise (see
:mod:`app.services.exceptions`) to a consistent HTTP status code and
:class:`~app.schemas.response.ErrorResponse` body, so no router needs
its own try/except translation logic. Also normalizes FastAPI's own
validation errors and any unexpected exception into the same envelope
shape.
"""

from __future__ import annotations

import logging
import uuid

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.services import (
    ConfigurationError,
    DependencyError,
    DuplicateResource,
    ExecutionError,
    InitializationError,
    OperationCancelled,
    ResourceNotFound,
    ServiceError,
    ServiceUnavailable,
    ValidationError as ServiceValidationError,
)
from app.schemas.response import ErrorDetail, ErrorResponse

__all__ = ["register_exception_handlers"]

logger = logging.getLogger("app.api.errors")

# Maps a Service Layer exception type to the HTTP status code and
# machine-readable error code it should surface as. Order matters:
# more specific subclasses must be matched before their base class,
# so this is consulted via an explicit ordered walk rather than a
# plain dict lookup (see ``_status_for_exception``).
_ERROR_STATUS_MAP: tuple[tuple[type[ServiceError], int, str], ...] = (
    (ResourceNotFound, status.HTTP_404_NOT_FOUND, "resource_not_found"),
    (DuplicateResource, status.HTTP_409_CONFLICT, "duplicate_resource"),
    (ServiceValidationError, status.HTTP_422_UNPROCESSABLE_ENTITY, "validation_error"),
    (OperationCancelled, status.HTTP_409_CONFLICT, "operation_cancelled"),
    (ServiceUnavailable, status.HTTP_503_SERVICE_UNAVAILABLE, "service_unavailable"),
    (DependencyError, status.HTTP_503_SERVICE_UNAVAILABLE, "dependency_error"),
    (InitializationError, status.HTTP_503_SERVICE_UNAVAILABLE, "initialization_error"),
    (ConfigurationError, status.HTTP_500_INTERNAL_SERVER_ERROR, "configuration_error"),
    (ExecutionError, status.HTTP_502_BAD_GATEWAY, "execution_error"),
    (ServiceError, status.HTTP_500_INTERNAL_SERVER_ERROR, "service_error"),
)


def _status_for_exception(exc: ServiceError) -> tuple[int, str]:
    """Resolve the HTTP status code and error code for a service exception.

    Args:
        exc: The raised service-layer exception.

    Returns:
        A ``(status_code, error_code)`` pair.
    """
    for exc_type, status_code, code in _ERROR_STATUS_MAP:
        if isinstance(exc, exc_type):
            return status_code, code
    return status.HTTP_500_INTERNAL_SERVER_ERROR, "service_error"


def _request_id(request: Request) -> str:
    """Fetch the request id middleware attached to this request, if any.

    Args:
        request: The current request.

    Returns:
        The correlated request id, or a freshly generated one as a
        fallback so every error response still carries one.
    """
    return getattr(request.state, "request_id", None) or str(uuid.uuid4())


def _is_public_surface(request: Request) -> bool:
    """True for endpoints reachable by anonymous visitors (public library + AI tutor)."""
    path = request.url.path
    return "/public/" in path or "/chat" in path


def register_exception_handlers(app: FastAPI) -> None:
    """Register every global exception handler on the FastAPI application.

    Args:
        app: The application instance to attach handlers to.
    """

    @app.exception_handler(ServiceError)
    async def handle_service_error(request: Request, exc: ServiceError) -> JSONResponse:
        """Translate any Business Service Layer error into a typed HTTP response."""
        status_code, code = _status_for_exception(exc)
        request_id = _request_id(request)
        if status_code >= status.HTTP_500_INTERNAL_SERVER_ERROR:
            logger.error("request_id=%s service_error=%s", request_id, exc, exc_info=exc)
        else:
            logger.info("request_id=%s service_error=%s", request_id, exc)
        message = exc.message
        if status_code >= status.HTTP_500_INTERNAL_SERVER_ERROR and _is_public_surface(request):
            # Visitors get a generic message; the full reason is in the server log under request_id.
            message = "The service could not complete this request. Please try again."
        body = ErrorResponse(
            error=ErrorDetail(code=code, message=message),
            request_id=request_id,
        )
        return JSONResponse(status_code=status_code, content=body.model_dump())

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        """Translate FastAPI/Pydantic request validation failures into the standard envelope."""
        request_id = _request_id(request)
        first_error = exc.errors()[0] if exc.errors() else {}
        field = ".".join(str(part) for part in first_error.get("loc", [])) or None
        body = ErrorResponse(
            error=ErrorDetail(
                code="request_validation_error",
                message=first_error.get("msg", "Request validation failed."),
                field=field,
            ),
            request_id=request_id,
            meta={"errors": exc.errors()},
        )
        return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=body.model_dump())

    @app.exception_handler(HTTPException)
    async def handle_http_exception(request: Request, exc: HTTPException) -> JSONResponse:
        """Translate a raised ``HTTPException`` (e.g. from auth) into the standard envelope."""
        request_id = _request_id(request)
        body = ErrorResponse(
            error=ErrorDetail(code="http_error", message=str(exc.detail)),
            request_id=request_id,
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump(), headers=exc.headers)

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        """Catch-all handler so an unanticipated error never leaks a raw traceback."""
        request_id = _request_id(request)
        logger.error("request_id=%s unhandled_error=%s", request_id, exc, exc_info=exc)
        body = ErrorResponse(
            error=ErrorDetail(code="internal_error", message="An unexpected error occurred."),
            request_id=request_id,
        )
        return JSONResponse(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content=body.model_dump())
