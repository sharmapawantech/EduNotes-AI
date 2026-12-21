"""Persistence layer for the ``Chunk`` entity.

Chunks are the text segments a video's transcript is split into
upstream (by the Pipeline layer) before embedding. This repository
only stores and retrieves those segments — see the module docstring in
:mod:`app.repositories.base` for why the mapped ``Chunk`` class is
injected rather than imported.
"""

from __future__ import annotations

from typing import Any, Generic, Sequence, TypeVar

from sqlalchemy.exc import IntegrityError as SqlAlchemyIntegrityError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.base import BaseRepository
from app.repositories.exceptions import DuplicateEntityError, RepositoryError

T = TypeVar("T")

__all__ = ["ChunkRepository"]


class ChunkRepository(BaseRepository[T], Generic[T]):
    """Repository encapsulating every persistence operation on ``Chunk`` rows."""

    def __init__(self, session: AsyncSession, model: type[T]) -> None:
        """Bind this repository to a session and the ``Chunk`` mapped class.

        Args:
            session: The shared ``AsyncSession`` to operate on.
            model: The mapped ``Chunk`` entity class.
        """
        super().__init__(session, model)

    async def save_chunks(self, chunks: Sequence[T]) -> list[T]:
        """Persist a batch of chunks in a single flush.

        Args:
            chunks: Fully constructed, not-yet-persisted chunk
                instances, typically all belonging to one video.

        Returns:
            The same chunks, refreshed with database-generated values,
            in the order given.

        Raises:
            DuplicateEntityError: If the batch insert violates a
                uniqueness constraint.
            RepositoryError: If the batch insert fails for any other
                reason.
        """
        if not chunks:
            return []

        self.session.add_all(chunks)
        try:
            await self.session.flush()
            for chunk in chunks:
                await self.session.refresh(chunk)
        except SqlAlchemyIntegrityError as exc:
            raise DuplicateEntityError(
                f"Batch insert of {len(chunks)} {self._model_name()} row(s) "
                f"violated a uniqueness constraint: {exc}",
                entity_name=self._model_name(),
            ) from exc
        except SQLAlchemyError as exc:
            raise RepositoryError(
                f"Failed to save {len(chunks)} {self._model_name()} row(s): {exc}",
                entity_name=self._model_name(),
            ) from exc
        return list(chunks)

    async def find_by_video(
        self,
        video_id: Any,
        *,
        offset: int = 0,
        limit: int = 1000,
    ) -> list[T]:
        """List chunks belonging to a given video.

        Args:
            video_id: The owning video's primary key.
            offset: Number of matching rows to skip.
            limit: Maximum number of rows to return.

        Returns:
            The matching chunks.
        """
        return await self.list(offset=offset, limit=limit, video_id=video_id)

    async def delete(self, chunk_id: Any) -> bool:  # type: ignore[override]
        """Delete a single chunk by primary key.

        Args:
            chunk_id: The primary key of the chunk to delete.

        Returns:
            ``True`` if a row was deleted, ``False`` otherwise.
        """
        return await super().delete(chunk_id)

    async def delete_by_video(self, video_id: Any) -> int:
        """Delete every chunk belonging to a given video.

        Args:
            video_id: The owning video's primary key.

        Returns:
            The number of chunks deleted.
        """
        chunks = await self.find_by_video(video_id, limit=1_000_000)
        for chunk in chunks:
            await self.session.delete(chunk)
        if chunks:
            try:
                await self.session.flush()
            except SQLAlchemyError as exc:
                raise RepositoryError(
                    f"Failed to delete {self._model_name()} rows for video_id={video_id!r}: {exc}",
                    entity_name=self._model_name(),
                ) from exc
        return len(chunks)

    async def count(self, **filters: Any) -> int:  # type: ignore[override]
        """Count chunks matching equality filters, e.g. ``video_id=...``.

        Args:
            **filters: Column-name/value pairs.

        Returns:
            The number of matching chunks.
        """
        return await super().count(**filters)
