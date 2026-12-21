"""Persistence layer for the ``Video`` entity.

Handles only persistence for videos (create/read/update/delete plus
video-specific lookups such as status, course, and pipeline stage).
Ingestion, transcription, embedding, and every other pipeline concern
live in the Pipeline/Provider layers and are out of scope here — see
the module docstring in :mod:`app.repositories.base` for why the
mapped ``Video`` class is injected rather than imported.
"""

from __future__ import annotations

from typing import Any, Generic, Optional, TypeVar

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.base import BaseRepository
from app.repositories.exceptions import RepositoryError

T = TypeVar("T")

__all__ = ["VideoRepository"]


class VideoRepository(BaseRepository[T], Generic[T]):
    """Repository encapsulating every persistence operation on ``Video`` rows.

    Beyond generic CRUD (inherited from
    :class:`~app.repositories.base.BaseRepository`), this repository
    adds the video-specific lookups a Service Layer needs: filtering
    by course, pipeline stage, or readiness, status transitions, and
    duplicate-filename checks.
    """

    def __init__(self, session: AsyncSession, model: type[T]) -> None:
        """Bind this repository to a session and the ``Video`` mapped class.

        Args:
            session: The shared ``AsyncSession`` to operate on.
            model: The mapped ``Video`` entity class.
        """
        super().__init__(session, model)

    async def get(self, video_id: Any) -> Optional[T]:
        """Fetch a video by primary key.

        Args:
            video_id: The video's primary key.

        Returns:
            The matching video, or ``None`` if not found.
        """
        return await self.get_by_id(video_id)

    async def update_status(self, video_id: Any, status: Any) -> Optional[T]:
        """Transition a video's ``status`` field.

        Args:
            video_id: The primary key of the video to update.
            status: The new status value (e.g. an enum member or a
                plain string, matching however ``Video.status`` is
                declared once the model exists).

        Returns:
            The updated video, or ``None`` if no video with
            ``video_id`` exists.
        """
        return await self.update(video_id, status=status)

    async def mark_failed(self, video_id: Any, failure_reason: Optional[str] = None) -> Optional[T]:
        """Mark a video as failed, optionally recording why.

        Args:
            video_id: The primary key of the video to update.
            failure_reason: Optional human-readable failure detail.
                Only applied if the mapped model defines a
                ``failure_reason`` column; silently ignored otherwise
                so this method works regardless of whether that column
                exists yet.

        Returns:
            The updated video, or ``None`` if no video with
            ``video_id`` exists.
        """
        values: dict[str, Any] = {"status": "failed"}
        if failure_reason is not None and hasattr(self.model, "failure_reason"):
            values["failure_reason"] = failure_reason
        return await self.update(video_id, **values)

    async def find_by_course(
        self,
        course_id: Any,
        *,
        offset: int = 0,
        limit: int = 100,
    ) -> list[T]:
        """List videos belonging to a given course.

        Args:
            course_id: The owning course's primary key.
            offset: Number of matching rows to skip.
            limit: Maximum number of rows to return.

        Returns:
            The matching videos.
        """
        return await self.list(offset=offset, limit=limit, course_id=course_id)

    async def find_by_pipeline_stage(
        self,
        pipeline_stage: Any,
        *,
        offset: int = 0,
        limit: int = 100,
    ) -> list[T]:
        """List videos currently sitting at a given pipeline stage.

        Args:
            pipeline_stage: The pipeline stage to filter by.
            offset: Number of matching rows to skip.
            limit: Maximum number of rows to return.

        Returns:
            The matching videos.
        """
        return await self.list(offset=offset, limit=limit, pipeline_stage=pipeline_stage)

    async def find_ready(self, *, offset: int = 0, limit: int = 100) -> list[T]:
        """List videos whose status marks them ready for downstream use.

        Args:
            offset: Number of matching rows to skip.
            limit: Maximum number of rows to return.

        Returns:
            Videos with ``status == "ready"``.
        """
        return await self.list(offset=offset, limit=limit, status="ready")

    async def find_failed(self, *, offset: int = 0, limit: int = 100) -> list[T]:
        """List videos whose status is failed.

        Args:
            offset: Number of matching rows to skip.
            limit: Maximum number of rows to return.

        Returns:
            Videos with ``status == "failed"``.
        """
        return await self.list(offset=offset, limit=limit, status="failed")

    async def exists_by_filename(self, filename: str) -> bool:
        """Check whether a video with the given filename already exists.

        Args:
            filename: The filename to check for.

        Returns:
            ``True`` if a video with this filename exists.
        """
        return await self.exists(filename=filename)

    async def search(self, query: str, *, offset: int = 0, limit: int = 100) -> list[T]:
        """Case-insensitive substring search across title and filename.

        Args:
            query: The substring to search for.
            offset: Number of matching rows to skip.
            limit: Maximum number of rows to return.

        Returns:
            Matching videos, ordered by database default order.

        Raises:
            RepositoryError: If neither a ``title`` nor a ``filename``
                column is defined on the mapped model, or if the query
                fails.
        """
        searchable_columns = [
            column
            for column in (getattr(self.model, "title", None), getattr(self.model, "filename", None))
            if column is not None
        ]
        if not searchable_columns:
            raise RepositoryError(
                f"{self._model_name()} defines neither 'title' nor 'filename'; "
                "cannot perform a text search.",
                entity_name=self._model_name(),
            )

        pattern = f"%{query}%"
        stmt = (
            select(self.model)
            .where(or_(*(column.ilike(pattern) for column in searchable_columns)))
            .offset(offset)
            .limit(limit)
        )
        try:
            result = await self.session.execute(stmt)
        except Exception as exc:  # noqa: BLE001 - re-raised as a repository error below
            raise RepositoryError(
                f"Search failed for {self._model_name()}: {exc}",
                entity_name=self._model_name(),
            ) from exc
        return list(result.scalars().all())

    async def list_filtered(
        self,
        *,
        owner_id: Optional[Any] = None,
        course_id: Optional[Any] = None,
        folder_id: Optional[Any] = None,
        unfiled_only: bool = False,
        status: Optional[str] = None,
        is_published: Optional[bool] = None,
        search: Optional[str] = None,
        sort: str = "newest",
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[T], int]:
        """Query videos with optional filters, search, sorting, and pagination."""
        stmt = select(self.model)
        count_stmt = select(func.count()).select_from(self.model)

        def _where(expr: Any) -> None:
            nonlocal stmt, count_stmt
            stmt = stmt.where(expr)
            count_stmt = count_stmt.where(expr)

        if owner_id is not None and hasattr(self.model, "owner_id"):
            _where(self.model.owner_id == owner_id)  # type: ignore[attr-defined]
        if course_id is not None and hasattr(self.model, "course_id"):
            _where(self.model.course_id == course_id)  # type: ignore[attr-defined]
        if unfiled_only and hasattr(self.model, "folder_id"):
            _where(self.model.folder_id.is_(None))  # type: ignore[attr-defined]
        elif folder_id is not None and hasattr(self.model, "folder_id"):
            _where(self.model.folder_id == folder_id)  # type: ignore[attr-defined]
        if status is not None and hasattr(self.model, "status"):
            _where(self.model.status == status)  # type: ignore[attr-defined]
        if is_published is not None and hasattr(self.model, "is_published"):
            _where(self.model.is_published.is_(is_published))  # type: ignore[attr-defined]
        if search and search.strip():
            pattern = f"%{search.strip()}%"
            clauses = []
            for col_name in ("title", "filename", "description"):
                col = getattr(self.model, col_name, None)
                if col is not None:
                    clauses.append(col.ilike(pattern))
            if clauses:
                _where(or_(*clauses))

        order_map = {
            "newest": (self.model.created_at.desc(), self.model.id.desc()),  # type: ignore[attr-defined]
            "oldest": (self.model.created_at.asc(), self.model.id.asc()),  # type: ignore[attr-defined]
            "title": (self.model.title.asc(), self.model.id.asc()),  # type: ignore[attr-defined]
            "title_desc": (self.model.title.desc(), self.model.id.desc()),  # type: ignore[attr-defined]
            "published": (
                self.model.published_at.desc().nulls_last(),  # type: ignore[attr-defined]
                self.model.created_at.desc(),  # type: ignore[attr-defined]
            ),
        }
        order_clauses = order_map.get(sort, order_map["newest"])
        offset = max(page - 1, 0) * page_size
        stmt = stmt.order_by(*order_clauses).offset(offset).limit(page_size)

        try:
            items = list((await self.session.execute(stmt)).scalars().all())
            total = int((await self.session.execute(count_stmt)).scalar_one())
        except Exception as exc:  # noqa: BLE001
            raise RepositoryError(
                f"Filtered list failed for {self._model_name()}: {exc}",
                entity_name=self._model_name(),
            ) from exc
        return items, total

    async def clear_folder(self, folder_id: Any) -> int:
        """Detach all videos from a folder (setting ``folder_id = None``) without deleting them."""
        videos = await self.list(limit=1_000_000, folder_id=folder_id)
        for video in videos:
            video.folder_id = None  # type: ignore[attr-defined]
        if videos:
            await self.session.flush()
        return len(videos)
