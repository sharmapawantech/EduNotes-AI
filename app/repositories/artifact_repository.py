"""Persistence layer for generated ``Artifact`` rows.

An artifact is a persisted record of *something a pipeline produced*
for a video (a transcript file, a summary, a set of slides, etc.) —
this repository only stores and retrieves those records. It never
generates artifacts, touches files, or calls a provider; see the
module docstring in :mod:`app.repositories.base` for why the mapped
``Artifact`` class is injected rather than imported.
"""

from __future__ import annotations

from typing import Any, Generic, Optional, TypeVar

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.base import BaseRepository
from app.repositories.exceptions import RepositoryError

T = TypeVar("T")

__all__ = ["ArtifactRepository"]


class ArtifactRepository(BaseRepository[T], Generic[T]):
    """Repository encapsulating every persistence operation on ``Artifact`` rows."""

    def __init__(self, session: AsyncSession, model: type[T]) -> None:
        """Bind this repository to a session and the ``Artifact`` mapped class.

        Args:
            session: The shared ``AsyncSession`` to operate on.
            model: The mapped ``Artifact`` entity class.
        """
        super().__init__(session, model)

    async def update_status(self, artifact_id: Any, status: Any) -> Optional[T]:
        """Transition an artifact's ``status`` field.

        Args:
            artifact_id: The primary key of the artifact to update.
            status: The new status value.

        Returns:
            The updated artifact, or ``None`` if no artifact with
            ``artifact_id`` exists.
        """
        return await self.update(artifact_id, status=status)

    async def find_by_video(
        self,
        video_id: Any,
        *,
        offset: int = 0,
        limit: int = 100,
    ) -> list[T]:
        """List artifacts produced for a given video.

        Args:
            video_id: The owning video's primary key.
            offset: Number of matching rows to skip.
            limit: Maximum number of rows to return.

        Returns:
            The matching artifacts.
        """
        return await self.list(offset=offset, limit=limit, video_id=video_id)

    async def find_by_type(
        self,
        artifact_type: Any,
        *,
        offset: int = 0,
        limit: int = 100,
    ) -> list[T]:
        """List artifacts of a given type, across all videos.

        Args:
            artifact_type: The artifact type to filter by.
            offset: Number of matching rows to skip.
            limit: Maximum number of rows to return.

        Returns:
            The matching artifacts.
        """
        return await self.list(offset=offset, limit=limit, type=artifact_type)

    async def find_completed(
        self,
        *,
        video_id: Optional[Any] = None,
        offset: int = 0,
        limit: int = 100,
    ) -> list[T]:
        """List artifacts whose status is completed.

        Args:
            video_id: Optionally restrict results to one video.
            offset: Number of matching rows to skip.
            limit: Maximum number of rows to return.

        Returns:
            Completed artifacts, optionally scoped to ``video_id``.
        """
        filters: dict[str, Any] = {"status": "completed"}
        if video_id is not None:
            filters["video_id"] = video_id
        return await self.list(offset=offset, limit=limit, **filters)

    async def find_failed(
        self,
        *,
        video_id: Optional[Any] = None,
        offset: int = 0,
        limit: int = 100,
    ) -> list[T]:
        """List artifacts whose status is failed.

        Args:
            video_id: Optionally restrict results to one video.
            offset: Number of matching rows to skip.
            limit: Maximum number of rows to return.

        Returns:
            Failed artifacts, optionally scoped to ``video_id``.
        """
        filters: dict[str, Any] = {"status": "failed"}
        if video_id is not None:
            filters["video_id"] = video_id
        return await self.list(offset=offset, limit=limit, **filters)


    async def delete_by_video(self, video_id: Any) -> int:
        """Delete every artifact record belonging to a video."""
        artifacts = await self.find_by_video(video_id, limit=1_000_000)
        for artifact in artifacts:
            await self.session.delete(artifact)
        if artifacts:
            try:
                await self.session.flush()
            except SQLAlchemyError as exc:
                raise RepositoryError(
                    f"Failed to delete {self._model_name()} rows for video_id={video_id!r}: {exc}",
                    entity_name=self._model_name(),
                ) from exc
        return len(artifacts)
