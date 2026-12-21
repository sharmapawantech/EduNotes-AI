"""Business orchestration for video folders."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from app.database.models.folder import Folder
from app.database.models.video import Video
from app.database.session import SessionFactory
from app.repositories import FolderRepository, UnitOfWork, VideoRepository
from app.services.base import BaseService
from app.services.exceptions import ResourceNotFound, ValidationError
from app.services.types import ExecutionState, OperationResult, ServiceResult

__all__ = ["FolderService", "FolderSummary"]


@dataclass(frozen=True, slots=True)
class FolderSummary:
    """Folder record enriched with its video count."""

    folder: Folder
    video_count: int
    published_video_count: int


class FolderService(BaseService):
    """Manages logical folders that organize educational videos.

    Deleting a folder NEVER deletes videos, storage bytes, transcripts,
    or FAISS records: videos in the deleted folder are detached safely
    (``folder_id = None``) and child folders have ``parent_id = None``.
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        settings: Optional[object] = None,
    ) -> None:
        super().__init__(
            name="folder",
            description="Manages folders and video-folder organization.",
            dependencies=("session_factory",),
            settings=settings,
        )
        self._session_factory = self._require_dependency(session_factory, "session_factory")

    async def _get_or_raise(self, repo: FolderRepository, folder_id: int) -> Folder:
        folder = await repo.find(folder_id)
        if folder is None:
            raise ResourceNotFound(
                f"No folder found with id={folder_id!r}.",
                service_name=self.name,
                resource_id=folder_id,
            )
        return folder

    async def _validate_parent(self, repo: FolderRepository, parent_id: Optional[int], folder_id: Optional[int] = None) -> None:
        if parent_id is None:
            return
        if folder_id is not None and parent_id == folder_id:
            raise ValidationError("A folder cannot be its own parent.", service_name=self.name)
        parent = await repo.find(parent_id)
        if parent is None:
            raise ResourceNotFound(
                f"Parent folder id={parent_id!r} not found.",
                service_name=self.name,
                resource_id=parent_id,
            )
        # Prevent ancestor cycles
        cursor = parent
        seen = {folder_id} if folder_id is not None else set()
        while cursor is not None and cursor.parent_id is not None:
            if cursor.parent_id in seen:
                raise ValidationError("Folder parent assignment would create a cycle.", service_name=self.name)
            seen.add(cursor.id)
            cursor = await repo.find(cursor.parent_id)

    async def create(
        self,
        *,
        name: str,
        description: Optional[str] = None,
        parent_id: Optional[int] = None,
        owner_id: Optional[int] = None,
    ) -> ServiceResult[FolderSummary]:
        started_at = self._start_operation("create")
        cleaned = (name or "").strip()
        if not cleaned:
            self._fail_operation("create", started_at, ValueError("empty name"))
            raise ValidationError("Folder name must not be empty.", service_name=self.name)

        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(FolderRepository, Folder)
            await self._validate_parent(repo, parent_id)
            folder = await repo.create(
                Folder(
                    name=cleaned[:255],
                    description=description.strip() if isinstance(description, str) else description,
                    parent_id=parent_id,
                    owner_id=owner_id,
                )
            )
            await uow.commit()

        self._complete_operation("create", started_at)
        return ServiceResult.ok(FolderSummary(folder=folder, video_count=0, published_video_count=0), started_at=started_at)

    async def fetch(self, *, folder_id: int) -> ServiceResult[FolderSummary]:
        started_at = self._start_operation("fetch")
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(FolderRepository, Folder)
            video_repo = uow.repository(VideoRepository, Video)
            folder = await self._get_or_raise(repo, folder_id)
            video_count = await video_repo.count(folder_id=folder_id)
            published_count = await video_repo.count(folder_id=folder_id, is_published=True)

        self._complete_operation("fetch", started_at)
        return ServiceResult.ok(
            FolderSummary(folder=folder, video_count=video_count, published_video_count=published_count),
            started_at=started_at,
        )

    async def list(
        self,
        *,
        owner_id: Optional[int] = None,
        parent_id: Optional[int] = None,
        search: Optional[str] = None,
        published_only: bool = False,
        offset: int = 0,
        limit: int = 200,
    ) -> ServiceResult[list[FolderSummary]]:
        started_at = self._start_operation("list")
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(FolderRepository, Folder)
            folders = await repo.list_folders(
                owner_id=owner_id,
                parent_id=parent_id,
                search=search,
                offset=offset,
                limit=limit,
            )
            total_counts = await repo.count_videos_by_folder(Video, published_only=False)
            pub_counts = await repo.count_videos_by_folder(Video, published_only=True)

        summaries: list[FolderSummary] = []
        for folder in folders:
            pub_count = pub_counts.get(folder.id, 0)
            if published_only and pub_count == 0:
                continue
            summaries.append(
                FolderSummary(
                    folder=folder,
                    video_count=total_counts.get(folder.id, 0),
                    published_video_count=pub_count,
                )
            )
        self._complete_operation("list", started_at)
        return ServiceResult.ok(summaries, started_at=started_at)

    async def update(
        self,
        *,
        folder_id: int,
        name: Optional[str] = None,
        description: Optional[str] = None,
        parent_id: Optional[int] = None,
        update_parent: bool = False,
    ) -> ServiceResult[FolderSummary]:
        started_at = self._start_operation("update")
        values: dict[str, object] = {}
        if name is not None:
            cleaned = name.strip()
            if not cleaned:
                raise ValidationError("Folder name must not be empty.", service_name=self.name)
            values["name"] = cleaned[:255]
        if description is not None:
            values["description"] = description.strip() or None

        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(FolderRepository, Folder)
            video_repo = uow.repository(VideoRepository, Video)
            await self._get_or_raise(repo, folder_id)
            if update_parent:
                await self._validate_parent(repo, parent_id, folder_id=folder_id)
                values["parent_id"] = parent_id
            folder = await repo.update(folder_id, **values) if values else await repo.find(folder_id)
            video_count = await video_repo.count(folder_id=folder_id)
            published_count = await video_repo.count(folder_id=folder_id, is_published=True)
            await uow.commit()

        self._complete_operation("update", started_at)
        return ServiceResult.ok(
            FolderSummary(folder=folder, video_count=video_count, published_video_count=published_count),  # type: ignore[arg-type]
            started_at=started_at,
        )

    async def delete(self, *, folder_id: int) -> OperationResult:
        """Delete a folder while safely preserving all videos inside it."""
        started_at = self._start_operation("delete")
        async with UnitOfWork(self._session_factory) as uow:
            folder_repo = uow.repository(FolderRepository, Folder)
            video_repo = uow.repository(VideoRepository, Video)
            await self._get_or_raise(folder_repo, folder_id)

            detached_videos = await video_repo.clear_folder(folder_id)
            children = await folder_repo.list_folders(parent_id=folder_id, limit=10_000)
            for child in children:
                child.parent_id = None  # type: ignore[attr-defined]
            await folder_repo.delete(folder_id)
            await uow.commit()

        duration_ms = self._complete_operation("delete", started_at)
        return OperationResult(
            operation="delete",
            success=True,
            message=f"Folder {folder_id} deleted; {detached_videos} video(s) safely moved to Unfiled.",
            execution_state=ExecutionState.SUCCEEDED,
            duration_ms=duration_ms,
        )
