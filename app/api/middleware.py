"""HTTP middleware for the Application Layer.

Registers CORS (configured from the immutable
``Settings.security.allowed_origins``) plus a single custom
middleware that stamps every request with a correlation id, times its
execution, and emits one structured log line per request/response
pair. Kept as one middleware (rather than three separate
``BaseHTTPMiddleware`` layers) since request id, timing, and logging
all need the same before/after hook and share the same request-scoped
state.
"""

from __future__ import annotations

import logging
import time
import uuid

from fastapi import FastAPI
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.config import Settings

__all__ = ["register_middleware", "RequestContextMiddleware"]

logger = logging.getLogger("app.api.request")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Stamps a request id, measures duration, and logs each request.

    Attributes:
        request_id_header: Header name the correlation id is read
            from (if the caller supplied one) and always echoed back
            under.
    """

    def __init__(self, app, *, request_id_header: str) -> None:  # noqa: ANN001 - Starlette app type
        """Bind the configured request-id header name.

        Args:
            app: The wrapped ASGI application.
            request_id_header: Header name used to correlate a
                request across services, from
                ``Settings.logging.request_id_header``.
        """
        super().__init__(app)
        self._request_id_header = request_id_header

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        """Attach a request id, execute the request, and log its outcome.

        Args:
            request: The incoming request.
            call_next: The next handler in the middleware chain.

        Returns:
            The response, with the request id and execution time
            echoed back as headers.
        """
        request_id = request.headers.get(self._request_id_header) or str(uuid.uuid4())
        request.state.request_id = request_id
        started_at = time.perf_counter()

        logger.info(
            "request_id=%s method=%s path=%s started",
            request_id,
            request.method,
            request.url.path,
        )
        try:
            response = await call_next(request)
        except Exception:
            duration_ms = (time.perf_counter() - started_at) * 1000
            logger.exception(
                "request_id=%s method=%s path=%s failed after %.2fms",
                request_id,
                request.method,
                request.url.path,
                duration_ms,
            )
            raise

        duration_ms = (time.perf_counter() - started_at) * 1000
        response.headers[self._request_id_header] = request_id
        response.headers["X-Execution-Time-Ms"] = f"{duration_ms:.2f}"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        logger.info(
            "request_id=%s method=%s path=%s status=%s completed in %.2fms",
            request_id,
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
        )
        return response


def register_middleware(app: FastAPI, *, settings: Settings) -> None:
    """Register CORS and the request-context middleware on the application.

    Args:
        app: The application instance to attach middleware to.
        settings: Application settings, used for allowed CORS origins
            and the configured request-id header name.
    """
    app.add_middleware(
        RequestContextMiddleware,
        request_id_header=settings.logging.request_id_header,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.security.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[settings.logging.request_id_header, "X-Execution-Time-Ms"],
    )
