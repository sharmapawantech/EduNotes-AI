"""Unit of Work Pattern implementation.

``UnitOfWork`` owns exactly one ``AsyncSession`` for the lifetime of an
``async with`` block and hands that same session to every repository
built through :meth:`UnitOfWork.repository`, so several repositories
can participate in a single atomic transaction. On any unhandled
exception inside the block, the transaction is rolled back
automatically; on success, the caller must call
:meth:`UnitOfWork.commit` explicitly — commits are never implicit,
so a unit of work that forgets to call ``commit()`` is a silent no-op
rather than a silent partial write.

Typical usage::

    async with UnitOfWork(session_factory) as uow:
        video_repo = uow.repository(VideoRepository, Video)
        artifact_repo = uow.repository(ArtifactRepository, Artifact)

        video = await video_repo.create(Video(...))
        await artifact_repo.create(Artifact(video_id=video.id, ...))

        await uow.commit()
"""

from __future__ import annotations

from types import TracebackType
from typing import Any, Optional, TypeVar

from sqlalchemy.exc import IntegrityError as SqlAlchemyIntegrityError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import SessionFactory
from app.repositories.base import BaseRepository
from app.repositories.exceptions import DuplicateEntityError, TransactionError

R = TypeVar("R", bound=BaseRepository[Any])
T = TypeVar("T")

__all__ = ["UnitOfWork"]


class UnitOfWork:
    """Coordinates one atomic transaction across several repositories.

    Attributes:
        session: The active ``AsyncSession`` for this unit of work.
            ``None`` outside of an ``async with`` block.
    """

    def __init__(self, session_factory: SessionFactory) -> None:
        """Bind this unit of work to a session factory.

        No session is created until the unit of work is entered via
        ``async with``.

        Args:
            session_factory: Factory used to obtain the underlying
                ``AsyncSession`` for this unit of work.
        """
        self._session_factory = session_factory
        self._session_cm: Optional[Any] = None
        self.session: Optional[AsyncSession] = None

    async def __aenter__(self) -> "UnitOfWork":
        """Open a new session for the duration of the ``with`` block.

        Returns:
            This unit of work, with :attr:`session` populated.
        """
        self._session_cm = self._session_factory.session()
        self.session = await self._session_cm.__aenter__()
        return self

    async def __aexit__(
        self,
        exc_type: Optional[type[BaseException]],
        exc: Optional[BaseException],
        traceback: Optional[TracebackType],
    ) -> None:
        """Roll back on error, then always close the session.

        A successful block does *not* commit implicitly — the caller
        must have already called :meth:`commit`. This keeps "forgot to
        commit" failures visibly inert (nothing persists) rather than
        silently committing work the caller never explicitly finished.

        Args:
            exc_type: The exception type raised inside the block, if
                any.
            exc: The exception instance raised inside the block, if
                any.
            traceback: The traceback for ``exc``, if any.
        """
        try:
            if exc_type is not None and self.session is not None:
                await self.rollback()
        finally:
            if self._session_cm is not None:
                await self._session_cm.__aexit__(exc_type, exc, traceback)
            self.session = None
            self._session_cm = None

    def repository(self, repository_cls: type[R], model: type[T]) -> R:
        """Build a repository bound to this unit of work's shared session.

        Args:
            repository_cls: The repository class to instantiate (e.g.
                :class:`~app.repositories.video_repository.VideoRepository`).
            model: The mapped entity class the repository should
                operate on.

        Returns:
            A repository instance sharing this unit of work's session.

        Raises:
            TransactionError: If called outside an active ``async
                with`` block.
        """
        if self.session is None:
            raise TransactionError(
                "Cannot build a repository: this UnitOfWork has no active "
                "session. Use 'async with UnitOfWork(...) as uow: ...'."
            )
        return repository_cls(self.session, model)

    async def commit(self) -> None:
        """Commit every change made through this unit of work's session.

        Raises:
            TransactionError: If called outside an active session, or
                if the commit fails for a non-integrity reason.
            DuplicateEntityError: If the commit fails due to a
                uniqueness constraint violation.
        """
        self._require_active_session()
        assert self.session is not None
        try:
            await self.session.commit()
        except SqlAlchemyIntegrityError as exc:
            await self.session.rollback()
            raise DuplicateEntityError(
                f"Commit violated a uniqueness constraint: {exc}"
            ) from exc
        except SQLAlchemyError as exc:
            raise TransactionError(f"Failed to commit unit of work: {exc}") from exc

    async def rollback(self) -> None:
        """Roll back every change made through this unit of work's session.

        Raises:
            TransactionError: If called outside an active session, or
                if the rollback itself fails.
        """
        self._require_active_session()
        assert self.session is not None
        try:
            await self.session.rollback()
        except SQLAlchemyError as exc:
            raise TransactionError(f"Failed to roll back unit of work: {exc}") from exc

    async def close(self) -> None:
        """Close the underlying session, if one is open.

        Safe to call multiple times or when no session is open.
        """
        if self.session is not None:
            await self.session.close()

    def _require_active_session(self) -> None:
        """Ensure this unit of work currently owns an open session.

        Raises:
            TransactionError: If no session is currently open.
        """
        if self.session is None:
            raise TransactionError(
                "No active session on this UnitOfWork. Use 'async with "
                "UnitOfWork(...) as uow: ...'."
            )
