"""Persistence layer for the ``Folder`` entity."""

from __future__ import annotations

from typing import Any, Generic, Optional, TypeVar

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.base import BaseRepository
from app.repositories.exceptions import RepositoryError

T = TypeVar("T")

__all__ = ["FolderRepository"]


class FolderRepository(BaseRepository[T], Generic[T]):
    """Repository encapsulating persistence operations on ``Folder`` rows."""

    def __init__(self, session: AsyncSession, model: type[T]) -> None:
        super().__init__(session, model)

    async def find(self, folder_id: Any) -> Optional[T]:
        return await self.get_by_id(folder_id)

    async def list_folders(
        self,
        *,
        owner_id: Optional[Any] = None,
        parent_id: Optional[Any] = None,
        search: Optional[str] = None,
        offset: int = 0,
        limit: int = 200,
    ) -> list[T]:
        stmt = select(self.model)
        if owner_id is not None and hasattr(self.model, "owner_id"):
            stmt = stmt.where(self.model.owner_id == owner_id)  # type: ignore[attr-defined]
        if parent_id is not None and hasattr(self.model, "parent_id"):
            stmt = stmt.where(self.model.parent_id == parent_id)  # type: ignore[attr-defined]
        if search and search.strip():
            pattern = f"%{search.strip()}%"
            clauses = [self.model.name.ilike(pattern)]  # type: ignore[attr-defined]
            if hasattr(self.model, "description"):
                clauses.append(self.model.description.ilike(pattern))  # type: ignore[attr-defined]
            stmt = stmt.where(or_(*clauses))
        stmt = stmt.order_by(self.model.name.asc(), self.model.id.asc()).offset(offset).limit(limit)  # type: ignore[attr-defined]
        try:
            result = await self.session.execute(stmt)
        except Exception as exc:  # noqa: BLE001
            raise RepositoryError(f"Failed to list folders: {exc}", entity_name=self._model_name()) from exc
        return list(result.scalars().all())

    async def count_videos_by_folder(
        self,
        video_model: type[Any],
        *,
        published_only: bool = False,
    ) -> dict[int, int]:
        """Return ``{folder_id: video_count}`` for all non-null folder references."""
        stmt = (
            select(video_model.folder_id, func.count(video_model.id))  # type: ignore[attr-defined]
            .where(video_model.folder_id.isnot(None))  # type: ignore[attr-defined]
        )
        if published_only and hasattr(video_model, "is_published"):
            stmt = stmt.where(video_model.is_published.is_(True))  # type: ignore[attr-defined]
        stmt = stmt.group_by(video_model.folder_id)  # type: ignore[attr-defined]
        try:
            result = await self.session.execute(stmt)
        except Exception as exc:  # noqa: BLE001
            raise RepositoryError(f"Failed to count folder videos: {exc}", entity_name=self._model_name()) from exc
        return {int(row[0]): int(row[1]) for row in result.all() if row[0] is not None}
