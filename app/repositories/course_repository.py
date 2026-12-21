"""Persistence layer for the ``Course`` entity.

Stores course records that videos are organized under. See the module
docstring in :mod:`app.repositories.base` for why the mapped
``Course`` class is injected rather than imported.
"""

from __future__ import annotations

from typing import Any, Generic, Optional, TypeVar

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.base import BaseRepository

T = TypeVar("T")

__all__ = ["CourseRepository"]


class CourseRepository(BaseRepository[T], Generic[T]):
    """Repository encapsulating every persistence operation on ``Course`` rows."""

    def __init__(self, session: AsyncSession, model: type[T]) -> None:
        """Bind this repository to a session and the ``Course`` mapped class.

        Args:
            session: The shared ``AsyncSession`` to operate on.
            model: The mapped ``Course`` entity class.
        """
        super().__init__(session, model)

    async def find(self, course_id: Any) -> Optional[T]:
        """Fetch a course by primary key.

        Args:
            course_id: The course's primary key.

        Returns:
            The matching course, or ``None`` if not found.
        """
        return await self.get_by_id(course_id)

    async def list(  # type: ignore[override]
        self,
        *,
        owner_id: Optional[Any] = None,
        offset: int = 0,
        limit: int = 100,
        **filters: Any,
    ) -> list[T]:
        """List courses, optionally scoped to an owner.

        Args:
            owner_id: Optionally restrict results to one owner's
                courses. Only applied if the mapped model defines an
                ``owner_id`` column.
            offset: Number of matching rows to skip.
            limit: Maximum number of rows to return.
            **filters: Additional equality filters.

        Returns:
            The matching courses.
        """
        if owner_id is not None and hasattr(self.model, "owner_id"):
            filters["owner_id"] = owner_id
        return await super().list(offset=offset, limit=limit, **filters)

    async def delete(self, course_id: Any) -> bool:  # type: ignore[override]
        """Delete a course by primary key.

        Args:
            course_id: The primary key of the course to delete.

        Returns:
            ``True`` if a row was deleted, ``False`` otherwise.
        """
        return await super().delete(course_id)
