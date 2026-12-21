"""Shared schema primitives used across the schema package.

Kept free of any domain-specific fields so every other schema module
can depend on it without risking a circular import.
"""

from __future__ import annotations

from typing import Generic, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field

__all__ = ["ORMModel", "PaginationParams", "PaginatedResponse"]

T = TypeVar("T")


class ORMModel(BaseModel):
    """Base model for response schemas populated from ORM/dataclass objects."""

    model_config = ConfigDict(from_attributes=True)


class PaginationParams(BaseModel):
    """Common pagination query parameters."""

    page: int = Field(default=1, ge=1, description="1-indexed page number.")
    page_size: int = Field(default=20, ge=1, le=200, description="Number of rows per page.")


class PaginatedResponse(BaseModel, Generic[T]):
    """Generic page-based paginated response envelope."""

    items: list[T]
    total: int
    page: int
    page_size: int

    @classmethod
    def build(cls, items: list[T], total: int, page: int, page_size: int) -> "PaginatedResponse[T]":
        """Construct a paginated response from raw values.

        Args:
            items: The page's items.
            total: Total matching rows across all pages.
            page: 1-indexed page number returned.
            page_size: Rows per page returned.

        Returns:
            A populated :class:`PaginatedResponse`.
        """
        return cls(items=items, total=total, page=page, page_size=page_size)


class MessageResponse(BaseModel):
    """Simple human-readable outcome message, for operations with no payload."""

    success: bool
    message: str
    operation: Optional[str] = None
    duration_ms: Optional[float] = None
