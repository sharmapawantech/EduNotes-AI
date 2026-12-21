"""Persistence layer for the ``User`` entity.

Stores account records. This repository never hashes passwords,
issues tokens, or performs any authentication/authorization logic —
that is Service Layer responsibility. See the module docstring in
:mod:`app.repositories.base` for why the mapped ``User`` class is
injected rather than imported.
"""

from __future__ import annotations

from typing import Any, Generic, Optional, TypeVar

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.base import BaseRepository
from app.repositories.exceptions import RepositoryError

T = TypeVar("T")

__all__ = ["UserRepository"]


class UserRepository(BaseRepository[T], Generic[T]):
    """Repository encapsulating every persistence operation on ``User`` rows."""

    def __init__(self, session: AsyncSession, model: type[T]) -> None:
        """Bind this repository to a session and the ``User`` mapped class.

        Args:
            session: The shared ``AsyncSession`` to operate on.
            model: The mapped ``User`` entity class.
        """
        super().__init__(session, model)

    async def find_by_email(self, email: str) -> Optional[T]:
        """Fetch a user by (case-insensitive) email address.

        Args:
            email: The email address to search for.

        Returns:
            The matching user, or ``None`` if no user has this email.

        Raises:
            RepositoryError: If the mapped model has no ``email``
                column.
        """
        if not hasattr(self.model, "email"):
            raise RepositoryError(
                f"{self._model_name()} has no 'email' field.",
                entity_name=self._model_name(),
            )
        matches = await self.list(limit=1, email=email.lower())
        return matches[0] if matches else None

    async def update(self, user_id: Any, **values: Any) -> Optional[T]:  # type: ignore[override]
        """Update an existing user's fields.

        Args:
            user_id: The primary key of the user to update.
            **values: Column-name/value pairs to assign, e.g.
                ``full_name=...``. Email addresses passed in
                ``values`` are lower-cased for consistency with
                :meth:`find_by_email`.

        Returns:
            The updated user, or ``None`` if no user with ``user_id``
            exists.
        """
        if "email" in values and isinstance(values["email"], str):
            values["email"] = values["email"].lower()
        return await super().update(user_id, **values)

    async def delete(self, user_id: Any) -> bool:  # type: ignore[override]
        """Delete a user by primary key.

        Args:
            user_id: The primary key of the user to delete.

        Returns:
            ``True`` if a row was deleted, ``False`` otherwise.
        """
        return await super().delete(user_id)

    async def exists(self, **filters: Any) -> bool:  # type: ignore[override]
        """Check whether a user matching the given filters exists.

        Args:
            **filters: Column-name/value pairs, e.g. ``email=...``.
                Email values are lower-cased for consistency with
                :meth:`find_by_email`.

        Returns:
            ``True`` if at least one matching user exists.
        """
        if "email" in filters and isinstance(filters["email"], str):
            filters["email"] = filters["email"].lower()
        return await super().exists(**filters)
