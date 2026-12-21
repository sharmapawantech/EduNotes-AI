"""Generic async Repository Pattern implementation.

``BaseRepository[T]`` implements every CRUD operation shared by every
concrete repository in this package exactly once, so that
``VideoRepository``, ``ArtifactRepository``, etc. only ever add
entity-specific query methods on top of it (see
:mod:`app.repositories.video_repository` and friends).

Design note — why the model class is injected rather than imported:
    Per the architecture this layer sits on top of (see
    ``app.database.models``, intentionally empty as of the previous
    phase), ORM entity classes (``Video``, ``Quiz``, ``User``, etc.)
    are a Service Layer concern defined in a later phase. This module
    must nonetheless compile and be fully functional *today*, and must
    never import a Provider, Storage, or Pipeline module, or contain
    business/schema logic of its own.

    The resolution is dependency injection: every repository receives
    its mapped class (``type[T]``) through its constructor rather than
    importing a concrete model module. Entity-specific repositories
    (e.g. :class:`~app.repositories.video_repository.VideoRepository`)
    stay fully generic over ``T`` and resolve columns by attribute
    name (``getattr(self.model, "status")``) instead of hardcoding a
    type-specific import. Once concrete models exist, callers (the
    Service Layer, or :class:`~app.repositories.unit_of_work.UnitOfWork`)
    simply pass the real class in — no repository code changes.
"""

from __future__ import annotations

from typing import Any, Generic, Optional, TypeVar

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError as SqlAlchemyIntegrityError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select

from app.repositories.exceptions import (
    DuplicateEntityError,
    InvalidFilterError,
    RepositoryError,
)

T = TypeVar("T")

__all__ = ["BaseRepository"]


class BaseRepository(Generic[T]):
    """Generic async CRUD repository over a single mapped entity type.

    This class contains only persistence mechanics: it issues
    SQLAlchemy statements against an injected ``AsyncSession`` and
    maps low-level ``sqlalchemy`` exceptions onto
    :mod:`app.repositories.exceptions` types. It never commits the
    session — committing (and rolling back) the surrounding
    transaction is the responsibility of
    :class:`~app.repositories.unit_of_work.UnitOfWork`, so that
    multiple repositories can safely participate in one atomic unit of
    work. Every write method flushes, which pushes SQL to the database
    and surfaces integrity errors immediately without ending the
    transaction.

    Attributes:
        session: The shared ``AsyncSession`` this repository issues
            statements against.
        model: The mapped entity class this repository persists.
    """

    def __init__(self, session: AsyncSession, model: type[T]) -> None:
        """Bind this repository to a session and a mapped entity class.

        Args:
            session: The ``AsyncSession`` to use for every operation.
                Typically shared across several repositories by a
                :class:`~app.repositories.unit_of_work.UnitOfWork`.
            model: The mapped entity class (a subclass of
                ``app.database.base.Base``) this repository persists.
        """
        self.session = session
        self.model = model

    async def create(self, entity: T) -> T:
        """Persist a new entity.

        The caller (Service Layer) is responsible for constructing the
        entity instance; this method only adds it to the session,
        flushes, and refreshes it so generated fields (primary key,
        server-side defaults, timestamps) are populated.

        Args:
            entity: A fully constructed, not-yet-persisted instance of
                ``T``.

        Returns:
            The same entity, refreshed with database-generated values.

        Raises:
            DuplicateEntityError: If the insert violates a uniqueness
                constraint.
            RepositoryError: If the insert fails for any other reason.
        """
        self.session.add(entity)
        await self._flush_and_refresh(entity)
        return entity

    async def get_by_id(self, entity_id: Any) -> Optional[T]:
        """Fetch a single entity by primary key.

        Args:
            entity_id: The primary key value to look up.

        Returns:
            The matching entity, or ``None`` if no row matches.

        Raises:
            RepositoryError: If the lookup fails.
        """
        try:
            return await self.session.get(self.model, entity_id)
        except SQLAlchemyError as exc:
            raise RepositoryError(
                f"Failed to fetch {self._model_name()} with id={entity_id!r}: {exc}",
                entity_name=self._model_name(),
            ) from exc

    async def update(self, entity_id: Any, **values: Any) -> Optional[T]:
        """Update an existing entity's fields by primary key.

        Args:
            entity_id: The primary key of the entity to update.
            **values: Column-name/value pairs to assign onto the
                entity before flushing.

        Returns:
            The updated entity, or ``None`` if no entity with
            ``entity_id`` exists.

        Raises:
            InvalidFilterError: If a keyword does not name an
                attribute defined on the model.
            DuplicateEntityError: If the update violates a uniqueness
                constraint.
            RepositoryError: If the update fails for any other reason.
        """
        entity = await self.get_by_id(entity_id)
        if entity is None:
            return None

        for field_name, value in values.items():
            if not hasattr(self.model, field_name):
                raise InvalidFilterError(
                    f"{self._model_name()} has no field '{field_name}'.",
                    entity_name=self._model_name(),
                )
            setattr(entity, field_name, value)

        await self._flush_and_refresh(entity)
        return entity

    async def delete(self, entity_id: Any) -> bool:
        """Delete an entity by primary key.

        Args:
            entity_id: The primary key of the entity to delete.

        Returns:
            ``True`` if a row was deleted, ``False`` if no entity with
            ``entity_id`` existed.

        Raises:
            RepositoryError: If the delete fails.
        """
        entity = await self.get_by_id(entity_id)
        if entity is None:
            return False

        try:
            await self.session.delete(entity)
            await self.session.flush()
        except SQLAlchemyError as exc:
            raise RepositoryError(
                f"Failed to delete {self._model_name()} with id={entity_id!r}: {exc}",
                entity_name=self._model_name(),
            ) from exc
        return True

    async def list(
        self,
        *,
        offset: int = 0,
        limit: int = 100,
        order_by: Any = None,
        **filters: Any,
    ) -> list[T]:
        """List entities matching equality filters, with pagination.

        Args:
            offset: Number of matching rows to skip.
            limit: Maximum number of rows to return.
            order_by: Optional column (or list of columns) to order
                results by, e.g. ``Model.created_at.desc()``.
            **filters: Column-name/value pairs. Each is combined with
                AND and matched by equality.

        Returns:
            The matching entities, in database order unless
            ``order_by`` is given.

        Raises:
            InvalidFilterError: If a keyword does not name an
                attribute defined on the model.
            RepositoryError: If the query fails.
        """
        stmt: Select = self._apply_filters(select(self.model), filters)
        if order_by is not None:
            stmt = stmt.order_by(*order_by) if isinstance(order_by, (list, tuple)) else stmt.order_by(order_by)
        stmt = stmt.offset(offset).limit(limit)

        try:
            result = await self.session.execute(stmt)
        except SQLAlchemyError as exc:
            raise RepositoryError(
                f"Failed to list {self._model_name()}: {exc}",
                entity_name=self._model_name(),
            ) from exc
        return list(result.scalars().all())

    async def count(self, **filters: Any) -> int:
        """Count entities matching equality filters.

        Args:
            **filters: Column-name/value pairs. Each is combined with
                AND and matched by equality.

        Returns:
            The number of matching rows.

        Raises:
            InvalidFilterError: If a keyword does not name an
                attribute defined on the model.
            RepositoryError: If the query fails.
        """
        stmt = self._apply_filters(select(func.count()).select_from(self.model), filters)
        try:
            result = await self.session.execute(stmt)
        except SQLAlchemyError as exc:
            raise RepositoryError(
                f"Failed to count {self._model_name()}: {exc}",
                entity_name=self._model_name(),
            ) from exc
        return int(result.scalar_one())

    async def list_paginated(
        self,
        *,
        page: int = 1,
        page_size: int = 20,
        **filters: Any,
    ) -> tuple[list[T], int]:
        """List entities with page-based pagination and a total row count.

        Args:
            page: 1-indexed page number.
            page_size: Number of rows per page.
            **filters: Additional equality filters, forwarded to
                :meth:`~app.repositories.base.BaseRepository.list`.

        Returns:
            A ``(items, total_count)`` tuple, where ``total_count`` is
            the number of rows matching ``filters`` across all pages.
        """
        offset = max(page - 1, 0) * page_size
        items = await self.list(offset=offset, limit=page_size, **filters)
        total = await self.count(**filters)
        return items, total

    async def exists(self, **filters: Any) -> bool:
        """Check whether any entity matches the given equality filters.

        Args:
            **filters: Column-name/value pairs. Each is combined with
                AND and matched by equality.

        Returns:
            ``True`` if at least one row matches, ``False`` otherwise.

        Raises:
            InvalidFilterError: If a keyword does not name an
                attribute defined on the model.
            RepositoryError: If the query fails.
        """
        return await self.count(**filters) > 0

    def _apply_filters(self, stmt: Select, filters: dict[str, Any]) -> Select:
        """Translate keyword filters into ``WHERE`` clauses.

        Args:
            stmt: The statement to add filters to.
            filters: Column-name/value pairs to AND together.

        Returns:
            The statement with equality filters applied.

        Raises:
            InvalidFilterError: If a keyword does not name an
                attribute defined on the model.
        """
        for field_name, value in filters.items():
            column = getattr(self.model, field_name, None)
            if column is None:
                raise InvalidFilterError(
                    f"{self._model_name()} has no field '{field_name}'.",
                    entity_name=self._model_name(),
                )
            stmt = stmt.where(column == value)
        return stmt

    async def _flush_and_refresh(self, entity: Any, *, label: Optional[str] = None) -> None:
        """Flush pending changes and refresh an entity's server-side state.

        Args:
            entity: The entity to refresh after flushing. Not
                restricted to ``T`` so subclasses can reuse this helper
                for closely related entities (e.g. a quiz attempt
                persisted alongside its quiz) without duplicating
                flush/exception-mapping logic.
            label: Optional entity-name override used in error
                messages, for when ``entity`` is not an instance of
                :attr:`model`. Defaults to :attr:`model`'s name.

        Raises:
            DuplicateEntityError: If flushing violates a uniqueness
                constraint.
            RepositoryError: If flushing fails for any other reason.
        """
        entity_label = label or self._model_name()
        try:
            await self.session.flush()
            await self.session.refresh(entity)
        except SqlAlchemyIntegrityError as exc:
            raise DuplicateEntityError(
                f"{entity_label} write violated a uniqueness constraint: {exc}",
                entity_name=entity_label,
            ) from exc
        except SQLAlchemyError as exc:
            raise RepositoryError(
                f"Failed to persist {entity_label}: {exc}",
                entity_name=entity_label,
            ) from exc

    def _model_name(self) -> str:
        """Return the mapped entity class's name, for error messages/logging.

        Returns:
            The model class's ``__name__``.
        """
        return getattr(self.model, "__name__", str(self.model))
