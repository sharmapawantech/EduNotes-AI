"""Standard API response envelopes.

Used by :mod:`app.api.errors` for every error response, so every
non-2xx response body returned by this API has an identical, typed
shape regardless of which router or exception produced it.
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field

__all__ = ["ErrorDetail", "ErrorResponse"]


class ErrorDetail(BaseModel):
    """A single structured error detail."""

    code: str = Field(description="Machine-readable error code, e.g. 'resource_not_found'.")
    message: str = Field(description="Human-readable error description.")
    field: Optional[str] = Field(default=None, description="Offending request field, if applicable.")


class ErrorResponse(BaseModel):
    """Consistent error envelope returned by every failed request."""

    success: bool = False
    error: ErrorDetail
    request_id: Optional[str] = None
    meta: Optional[dict[str, Any]] = None
