"""Persistence layer for the ``Embedding`` entity.

Embeddings are vector representations produced upstream (e.g. by
``all-MiniLM-L6-v2``) for a chunk. This repository stores metadata
about — and, where the mapped model stores it directly, the vector
for — each embedding. It never computes embeddings and never talks to
FAISS or any other vector index; see the module docstring in
:mod:`app.repositories.base` for why the mapped ``Embedding`` class is
injected rather than imported.
"""

from __future__ import annotations

from typing import Any, Generic, Optional, TypeVar

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.base import BaseRepository

T = TypeVar("T")

__all__ = ["EmbeddingRepository"]


class EmbeddingRepository(BaseRepository[T], Generic[T]):
    """Repository encapsulating every persistence operation on ``Embedding`` rows."""

    def __init__(self, session: AsyncSession, model: type[T]) -> None:
        """Bind this repository to a session and the ``Embedding`` mapped class.

        Args:
            session: The shared ``AsyncSession`` to operate on.
            model: The mapped ``Embedding`` entity class.
        """
        super().__init__(session, model)

    async def save(self, entity: T) -> T:
        """Persist a new embedding record.

        Args:
            entity: A fully constructed, not-yet-persisted embedding
                instance.

        Returns:
            The persisted embedding, refreshed with database-generated
            values.
        """
        return await self.create(entity)

    async def find(
        self,
        *,
        chunk_id: Optional[Any] = None,
        video_id: Optional[Any] = None,
        offset: int = 0,
        limit: int = 1000,
    ) -> list[T]:
        """List embedding records, optionally scoped to a chunk or video.

        Args:
            chunk_id: Optionally restrict results to one chunk. Only
                applied if the mapped model defines a ``chunk_id``
                column.
            video_id: Optionally restrict results to one video. Only
                applied if the mapped model defines a ``video_id``
                column.
            offset: Number of matching rows to skip.
            limit: Maximum number of rows to return.

        Returns:
            The matching embedding records.
        """
        filters: dict[str, Any] = {}
        if chunk_id is not None and hasattr(self.model, "chunk_id"):
            filters["chunk_id"] = chunk_id
        if video_id is not None and hasattr(self.model, "video_id"):
            filters["video_id"] = video_id
        return await self.list(offset=offset, limit=limit, **filters)

    async def delete(self, embedding_id: Any) -> bool:  # type: ignore[override]
        """Delete a single embedding record by primary key.

        Args:
            embedding_id: The primary key of the embedding to delete.

        Returns:
            ``True`` if a row was deleted, ``False`` otherwise.
        """
        return await super().delete(embedding_id)

    async def count(self, **filters: Any) -> int:  # type: ignore[override]
        """Count embedding records matching equality filters.

        Args:
            **filters: Column-name/value pairs, e.g. ``video_id=...``.

        Returns:
            The number of matching embedding records.
        """
        return await super().count(**filters)
