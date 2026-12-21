"""Business orchestration for the video upload/processing lifecycle.

``VideoService`` coordinates :class:`~app.database.models.video.Video`
persistence (via :class:`~app.repositories.video_repository.VideoRepository`),
raw bytes storage (via :class:`~app.storage.base.BaseStorage`), and
processing execution (via
:class:`~app.pipelines.manager.PipelineManager`). It never touches
Whisper, embeddings, or any other AI computation directly — that is
what the pipeline it starts eventually delegates to, once a concrete
``VideoPipeline`` is registered.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO, Optional, Union

from app.database.models.artifact import Artifact
from app.database.models.chunk import Chunk
from app.database.models.folder import Folder
from app.database.models.transcript import Transcript
from app.database.models.video import Video
from app.database.session import SessionFactory
from app.pipelines import (
    PipelineError,
    PipelineManager,
    PipelineProgress,
    PipelineType,
    VideoPipelineContext,
)
from app.repositories import (
    ArtifactRepository,
    ChunkRepository,
    FolderRepository,
    TranscriptRepository,
    UnitOfWork,
    VideoRepository,
)
from app.services.base import BaseService
from app.services.exceptions import ExecutionError, ResourceNotFound, ValidationError
from app.services.types import ExecutionState, OperationResult, ServiceResult
from app.storage import BaseStorage

logger = logging.getLogger(__name__)

__all__ = ["VideoService", "VideoStatusSnapshot"]

# Object-storage key prefix every uploaded video is stored under.
VIDEO_STORAGE_PREFIX = "videos"

STATUS_PENDING = "pending"
STATUS_PROCESSING = "processing"
STATUS_READY = "ready"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class VideoStatusSnapshot:
    """Combined database + pipeline status for a single video.

    Attributes:
        video_id: Primary key of the video.
        status: The video's persisted lifecycle status.
        pipeline_id: Identifier of the associated pipeline execution,
            if one has been started.
        pipeline_progress: The pipeline's current progress snapshot,
            if ``pipeline_id`` is set and still tracked by the
            :class:`~app.pipelines.manager.PipelineManager`.
        failure_reason: Human-readable failure detail, if
            ``status == "failed"``.
    """

    video_id: int
    status: str
    pipeline_id: Optional[str]
    pipeline_progress: Optional[PipelineProgress]
    failure_reason: Optional[str]


class VideoService(BaseService):
    """Orchestrates the upload, storage, and processing lifecycle of videos."""

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        storage: BaseStorage,
        pipeline_manager: PipelineManager,
        settings: Optional[object] = None,
    ) -> None:
        """Bind this service to its required collaborators.

        Args:
            session_factory: Shared database session factory, used to
                open a :class:`~app.repositories.unit_of_work.UnitOfWork`
                per operation.
            storage: The active storage backend videos are uploaded to
                and deleted from.
            pipeline_manager: Manager used to start, resume, retry,
                cancel, and check the status of processing pipelines.
            settings: Application settings override, forwarded to
                :class:`~app.services.base.BaseService`.
        """
        super().__init__(
            name="video",
            description="Uploads, stores, and orchestrates processing of videos.",
            dependencies=("session_factory", "storage", "pipeline_manager"),
            settings=settings,
        )
        self._session_factory = self._require_dependency(session_factory, "session_factory")
        self._storage = self._require_dependency(storage, "storage")
        self._pipeline_manager = self._require_dependency(pipeline_manager, "pipeline_manager")
        self._background_tasks: dict[int, asyncio.Task[Any]] = {}
        self._task_lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _object_key(self, filename: str) -> str:
        """Build the storage key a video's raw bytes are stored under.

        Args:
            filename: The video's original filename.

        Returns:
            The storage key, prefixed with :data:`VIDEO_STORAGE_PREFIX`.
        """
        suffix = Path(filename).suffix.lower()[:16]
        return f"{VIDEO_STORAGE_PREFIX}/{uuid.uuid4().hex}{suffix}"

    def _pipeline_context(self, video: Video) -> VideoPipelineContext:
        """Build the pipeline context used to process a video.

        Args:
            video: The video record to build a context for.

        Returns:
            A context identifying this video's processing execution.
        """
        return VideoPipelineContext(
            pipeline_id=f"video-{video.id}",
            pipeline_type=PipelineType.VIDEO_PROCESSING,
            video_id=str(video.id),
            source_object_key=video.object_key or "",
        )

    async def _get_video_or_raise(self, repo: VideoRepository, video_id: int) -> Video:
        """Fetch a video by id, raising a service-layer error if missing.

        Args:
            repo: The video repository to query.
            video_id: Primary key of the video to fetch.

        Returns:
            The matching video.

        Raises:
            ResourceNotFound: If no video exists with ``video_id``.
        """
        video = await repo.get(video_id)
        if video is None:
            raise ResourceNotFound(
                f"No video found with id={video_id!r}.",
                service_name=self.name,
                resource_id=video_id,
            )
        return video

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def upload(
        self,
        *,
        filename: str,
        data: Union[bytes, BinaryIO, Path, str],
        title: Optional[str] = None,
        description: Optional[str] = None,
        course_id: Optional[int] = None,
        folder_id: Optional[int] = None,
        owner_id: Optional[int] = None,
        content_type: Optional[str] = None,
    ) -> ServiceResult[Video]:
        """Store a video's bytes and create its tracking record.

        This does not start processing — call :meth:`reprocess` (or
        let :class:`~app.services.pipeline_service.PipelineService`
        do so) once the video should be processed.

        Args:
            filename: The video's original filename.
            data: The raw video bytes, a readable binary stream, or a path to a file.
            course_id: Primary key of the owning course, if any.
            owner_id: Primary key of the owning user, if any.
            content_type: MIME type of the upload, if known.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            created video record.

        Raises:
            ValidationError: If ``filename`` or ``data`` is empty.
        """
        started_at = self._start_operation("upload")
        if not filename:
            self._fail_operation("upload", started_at, ValueError("empty filename"))
            raise ValidationError("filename must not be empty.", service_name=self.name)
        if data is None:
            self._fail_operation("upload", started_at, ValueError("empty data"))
            raise ValidationError("data must not be empty.", service_name=self.name)

        try:
            clean_filename = Path(filename).name
            object_key = self._object_key(clean_filename)
            clean_title = (title or Path(clean_filename).stem.replace("_", " ").replace("-", " ").strip() or clean_filename)[:255]

            # Validate folder exists before uploading bytes if folder_id was supplied
            if folder_id is not None:
                async with UnitOfWork(self._session_factory) as uow:
                    folder_repo = uow.repository(FolderRepository, Folder)
                    if await folder_repo.find(folder_id) is None:
                        raise ResourceNotFound(
                            f"No folder found with id={folder_id!r}.",
                            service_name=self.name,
                            resource_id=folder_id,
                        )

            # Stream file paths cleanly across both local and remote storage backends
            uploaded_key: Optional[str] = None
            if isinstance(data, (Path, str)) and getattr(self._storage, "backend", None) != "local":
                with open(data, "rb") as stream_handle:
                    await self._storage.upload(object_key, stream_handle, content_type=content_type)
            else:
                await self._storage.upload(object_key, data, content_type=content_type)
            uploaded_key = object_key

            try:
                async with UnitOfWork(self._session_factory) as uow:
                    repo = uow.repository(VideoRepository, Video)
                    video = await repo.create(
                        Video(
                            filename=clean_filename,
                            title=clean_title,
                            description=description.strip() if isinstance(description, str) else description,
                            course_id=course_id,
                            folder_id=folder_id,
                            owner_id=owner_id,
                            object_key=object_key,
                            status=STATUS_PENDING,
                            pipeline_stage="uploaded",
                            is_published=False,
                        )
                    )
                    await uow.commit()
            except Exception:
                if uploaded_key:
                    try:
                        await self._storage.delete(uploaded_key)
                    except Exception:  # noqa: BLE001 - best-effort cleanup
                        logger.warning("Could not clean up orphaned object %s", uploaded_key)
                raise
        except ResourceNotFound:
            raise
        except Exception as exc:  # noqa: BLE001 - normalized into ServiceResult below
            self._fail_operation("upload", started_at, exc)
            raise ExecutionError(f"Video upload failed: {exc}", service_name=self.name) from exc

        self._complete_operation("upload", started_at)
        return ServiceResult.ok(video, started_at=started_at)

    async def _cancel_background_task(self, video_id: int) -> None:
        """Cancel and await a tracked background task without holding the task lock."""
        async with self._task_lock:
            task = self._background_tasks.get(video_id)
        if task is not None and not task.done() and task is not asyncio.current_task():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        async with self._task_lock:
            if self._background_tasks.get(video_id) is task:
                self._background_tasks.pop(video_id, None)

    async def delete(self, *, video_id: int) -> OperationResult:
        """Delete a video and its dependent database/storage artifacts safely."""
        started_at = self._start_operation("delete")

        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(VideoRepository, Video)
            video = await self._get_video_or_raise(repo, video_id)
            pipeline_id = video.pipeline_id
            was_processing = video.status == STATUS_PROCESSING

        # Stop processing before deleting any rows or storage objects.
        if was_processing:
            await self._cancel_background_task(video_id)
            if pipeline_id:
                try:
                    await self._pipeline_manager.cancel_pipeline(pipeline_id)
                except PipelineError as exc:
                    # The process may have restarted and lost its in-memory
                    # pipeline; deletion can still proceed after task cancellation.
                    logger.info("Pipeline %s was not available during video deletion: %s", pipeline_id, exc)

        artifact_keys: list[str] = []
        raw_object_key: Optional[str] = None
        try:
            async with UnitOfWork(self._session_factory) as uow:
                repo = uow.repository(VideoRepository, Video)
                video = await self._get_video_or_raise(repo, video_id)
                raw_object_key = video.object_key

                artifact_repo = uow.repository(ArtifactRepository, Artifact)
                artifacts = await artifact_repo.find_by_video(video_id, limit=1_000_000)
                artifact_keys = [a.object_key for a in artifacts if a.object_key]
                await artifact_repo.delete_by_video(video_id)

                # quizzes.video_id is ON DELETE SET NULL; explicitly remove
                # video-scoped quizzes while flashcards use their own cascade.
                from app.repositories.study_material_repository import StudyMaterialRepository

                await StudyMaterialRepository(uow.session).delete_video_quiz(video_id)

                chunk_repo = uow.repository(ChunkRepository, Chunk)
                await chunk_repo.delete_by_video(video_id)
                transcript_repo = uow.repository(TranscriptRepository, Transcript)
                existing_transcript = await transcript_repo.get(video_id)
                if existing_transcript is not None:
                    await transcript_repo.delete(existing_transcript.id)

                await repo.delete(video_id)
                await uow.commit()
        except ResourceNotFound:
            raise
        except Exception as exc:  # noqa: BLE001
            duration_ms = self._fail_operation("delete", started_at, exc)
            return OperationResult(
                operation="delete",
                success=False,
                message=str(exc),
                execution_state=ExecutionState.FAILED,
                duration_ms=duration_ms,
            )

        # Storage cleanup occurs after the DB transaction commits, so a
        # failed DB transaction never leaves a live record with missing bytes.
        for object_key in [raw_object_key, *artifact_keys]:
            if object_key:
                try:
                    await self._storage.delete(object_key)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Failed to delete storage object %s: %s", object_key, exc)

        # Best-effort cleanup of per-video chunk JSON + FAISS metadata reload.
        chunks_dir = Path(__file__).resolve().parents[2] / "legacy_ai" / "chunks"
        chunk_file = chunks_dir / f"video_{video_id}.json"
        had_chunk_file = chunk_file.exists()
        chunk_file.unlink(missing_ok=True)
        if had_chunk_file:
            try:
                from app.gateways import GatewayType, get_gateway_manager

                gm = await get_gateway_manager()
                remaining = list(chunks_dir.rglob("*.json")) if chunks_dir.exists() else []
                if remaining:
                    emb_gw = await gm.get_gateway(GatewayType.EMBEDDINGS)
                    await emb_gw.build_index()  # type: ignore[union-attr]
                else:
                    from app.config import get_settings

                    faiss_dirs = [
                        Path(get_settings().pipeline.faiss_index_dir),
                        chunks_dir.parent / "faiss_index",
                    ]
                    for fdir in faiss_dirs:
                        (fdir / "video_index.faiss").unlink(missing_ok=True)
                        (fdir / "metadata.json").unlink(missing_ok=True)
                ret_gw = await gm.get_gateway(GatewayType.RETRIEVAL)
                if hasattr(ret_gw, "reload_index"):
                    await ret_gw.reload_index()
            except Exception as exc:  # noqa: BLE001
                logger.warning("Post-delete FAISS refresh skipped for video_id=%s: %s", video_id, exc)

        duration_ms = self._complete_operation("delete", started_at)
        return OperationResult(
            operation="delete",
            success=True,
            message=f"Video {video_id} deleted.",
            execution_state=ExecutionState.SUCCEEDED,
            duration_ms=duration_ms,
        )

    async def reprocess(self, *, video_id: int) -> ServiceResult[Video]:
        """Run a video's pipeline without holding a DB session across long-running work."""
        started_at = self._start_operation("reprocess")

        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(VideoRepository, Video)
            video = await self._get_video_or_raise(repo, video_id)
            context = self._pipeline_context(video)
            await repo.update(
                video_id,
                status=STATUS_PROCESSING,
                pipeline_stage="uploaded",
                pipeline_id=context.pipeline_id,
                failure_reason=None,
            )
            await uow.commit()

        try:
            pipeline_result = await self._pipeline_manager.start_pipeline(
                context,
                replace_terminal=True,
            )
            if getattr(pipeline_result, "success", True) is False:
                raise PipelineError(
                    getattr(pipeline_result, "error_message", None) or "Video processing did not complete.",
                    pipeline_id=context.pipeline_id,
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            try:
                async with UnitOfWork(self._session_factory) as err_uow:
                    err_repo = err_uow.repository(VideoRepository, Video)
                    await err_repo.mark_failed(video_id, str(exc))
                    await err_repo.update(video_id, pipeline_stage="failed")
                    await err_uow.commit()
            except Exception:  # noqa: BLE001
                logger.exception("Could not persist failed status for video_id=%s.", video_id)
            self._fail_operation("reprocess", started_at, exc)
            return ServiceResult.fail(str(exc), started_at=started_at)

        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(VideoRepository, Video)
            video = await self._get_video_or_raise(repo, video_id)

        self._complete_operation("reprocess", started_at)
        return ServiceResult.ok(video, started_at=started_at)

    async def status(self, *, video_id: int) -> ServiceResult[VideoStatusSnapshot]:
        """Fetch a video's combined database and pipeline status.

        Args:
            video_id: Primary key of the video to check.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping a
            :class:`VideoStatusSnapshot`.

        Raises:
            ResourceNotFound: If no video exists with ``video_id``.
        """
        started_at = self._start_operation("status")
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(VideoRepository, Video)
            video = await self._get_video_or_raise(repo, video_id)

        progress: Optional[PipelineProgress] = None
        if video.pipeline_id:
            try:
                progress = self._pipeline_manager.get_status(video.pipeline_id)
            except PipelineError:
                progress = None

        snapshot = VideoStatusSnapshot(
            video_id=video.id,
            status=video.status,
            pipeline_id=video.pipeline_id,
            pipeline_progress=progress,
            failure_reason=video.failure_reason,
        )
        self._complete_operation("status", started_at)
        return ServiceResult.ok(snapshot, started_at=started_at)

    async def list(
        self,
        *,
        course_id: Optional[int] = None,
        owner_id: Optional[int] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> ServiceResult[tuple[list[Video], int]]:
        """List videos with pagination, optionally filtered by course.

        Args:
            course_id: Optional course ID to filter videos.
            owner_id: Optional owner ID to filter videos.
            page: 1-indexed page number (default: 1).
            page_size: Number of items per page (default: 20, max: 200).

        Returns:
            ServiceResult wrapping (items: list[Video], total: int).

        Raises:
            ValidationError: If page < 1 or page_size < 1.
        """
        started_at = self._start_operation("list")

        # Validate pagination params
        if page < 1:
            self._fail_operation("list", started_at, ValueError("page must be >= 1"))
            raise ValidationError("page must be >= 1", service_name=self.name)
        if page_size < 1 or page_size > 200:
            self._fail_operation("list", started_at, ValueError("page_size must be 1-200"))
            raise ValidationError("page_size must be between 1 and 200", service_name=self.name)

        try:
            async with UnitOfWork(self._session_factory) as uow:
                repo = uow.repository(VideoRepository, Video)
                # Use existing repository method
                # Only filter on values actually supplied: an equality
                # filter on ``None`` becomes ``IS NULL`` and hides every owned video.
                filters = {
                    key: value
                    for key, value in (("course_id", course_id), ("owner_id", owner_id))
                    if value is not None
                }
                items, total = await repo.list_paginated(page=page, page_size=page_size, **filters)
        except Exception as exc:  # noqa: BLE001
            self._fail_operation("list", started_at, exc)
            raise ExecutionError(f"Failed to list videos: {exc}", service_name=self.name) from exc

        self._complete_operation("list", started_at)
        return ServiceResult.ok((items, total), started_at=started_at)

    async def list_filtered(
        self,
        *,
        owner_id: Optional[int] = None,
        course_id: Optional[int] = None,
        folder_id: Optional[int] = None,
        unfiled_only: bool = False,
        status: Optional[str] = None,
        is_published: Optional[bool] = None,
        search: Optional[str] = None,
        sort: str = "newest",
        page: int = 1,
        page_size: int = 20,
    ) -> ServiceResult[tuple[list[Video], int]]:
        """List videos with search, folder/status/publication filters, sorting, and pagination."""
        started_at = self._start_operation("list_filtered")
        if page < 1:
            raise ValidationError("page must be >= 1", service_name=self.name)
        if page_size < 1 or page_size > 200:
            raise ValidationError("page_size must be between 1 and 200", service_name=self.name)
        try:
            async with UnitOfWork(self._session_factory) as uow:
                repo = uow.repository(VideoRepository, Video)
                items, total = await repo.list_filtered(
                    owner_id=owner_id,
                    course_id=course_id,
                    folder_id=folder_id,
                    unfiled_only=unfiled_only,
                    status=status,
                    is_published=is_published,
                    search=search,
                    sort=sort,
                    page=page,
                    page_size=page_size,
                )
        except Exception as exc:  # noqa: BLE001
            self._fail_operation("list_filtered", started_at, exc)
            raise ExecutionError(f"Failed to list videos: {exc}", service_name=self.name) from exc

        self._complete_operation("list_filtered", started_at)
        return ServiceResult.ok((items, total), started_at=started_at)

    async def dashboard_stats(self) -> ServiceResult[dict[str, Any]]:
        """Compute personal owner dashboard statistics."""
        started_at = self._start_operation("dashboard_stats")
        async with UnitOfWork(self._session_factory) as uow:
            video_repo = uow.repository(VideoRepository, Video)
            folder_repo = uow.repository(FolderRepository, Folder)
            total_videos = await video_repo.count()
            total_folders = await folder_repo.count()
            published_videos = await video_repo.count(is_published=True)
            unpublished_videos = await video_repo.count(is_published=False)
            processing_videos = await video_repo.count(status=STATUS_PROCESSING)
            pending_videos = await video_repo.count(status=STATUS_PENDING)
            ready_videos = await video_repo.count(status=STATUS_READY)
            failed_videos = await video_repo.count(status=STATUS_FAILED)
            recent_videos, _ = await video_repo.list_filtered(sort="newest", page=1, page_size=8)

        self._complete_operation("dashboard_stats", started_at)
        return ServiceResult.ok(
            {
                "total_videos": total_videos,
                "total_folders": total_folders,
                "published_videos": published_videos,
                "unpublished_videos": unpublished_videos,
                "processing_videos": processing_videos + pending_videos,
                "ready_videos": ready_videos,
                "failed_videos": failed_videos,
                "recent_videos": recent_videos,
            },
            started_at=started_at,
        )

    async def get_transcript_segments(self, *, video_id: int) -> ServiceResult[dict[str, Any]]:
        """Return transcript metadata + timestamped segments stored in DB chunks/artifact."""
        started_at = self._start_operation("get_transcript_segments")
        async with UnitOfWork(self._session_factory) as uow:
            video_repo = uow.repository(VideoRepository, Video)
            await self._get_video_or_raise(video_repo, video_id)
            transcript_repo = uow.repository(TranscriptRepository, Transcript)
            chunk_repo = uow.repository(ChunkRepository, Chunk)
            transcript = await transcript_repo.get(video_id)
            chunks = await chunk_repo.find_by_video(video_id, limit=5000)

        segments: list[dict[str, Any]] = []
        if transcript and transcript.output_path:
            out_path = Path(transcript.output_path)
            if out_path.exists():
                try:
                    raw = json.loads(out_path.read_text(encoding="utf-8"))
                    for seg in raw.get("segments", []):
                        text = str(seg.get("text") or "").strip()
                        if text:
                            segments.append(
                                {
                                    "start": float(seg.get("start") or 0.0),
                                    "end": float(seg.get("end") or 0.0),
                                    "text": text,
                                }
                            )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Could not read transcript artifact for video_id=%s: %s", video_id, exc)

        if not segments and chunks:
            ordered = sorted(chunks, key=lambda c: c.chunk_index)
            segments = [
                {
                    "start": float(c.start_seconds or 0.0),
                    "end": float(c.end_seconds or 0.0),
                    "text": c.text,
                }
                for c in ordered
            ]

        self._complete_operation("get_transcript_segments", started_at)
        return ServiceResult.ok(
            {
                "video_id": video_id,
                "language": transcript.language if transcript else "en",
                "full_text": transcript.full_text if transcript else " ".join(s["text"] for s in segments),
                "segments": segments,
            },
            started_at=started_at,
        )

    async def generate_summary(self, *, video_id: int) -> ServiceResult[Video]:
        """Generate and persist summary + chapters from the video's timestamped chunks."""
        from app.services.summary_service import generate_summary_and_chapters

        started_at = self._start_operation("generate_summary")
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(VideoRepository, Video)
            video = await self._get_video_or_raise(repo, video_id)
            chunk_repo = uow.repository(ChunkRepository, Chunk)
            chunks = await chunk_repo.find_by_video(video_id, limit=5000)

        ordered_chunks = [
            {
                "start_seconds": float(c.start_seconds or 0.0),
                "end_seconds": float(c.end_seconds or 0.0),
                "text": c.text,
            }
            for c in sorted(chunks, key=lambda c: c.chunk_index)
        ]
        if not ordered_chunks:
            raise ValidationError("No transcript chunks available to summarize for this video.", service_name=self.name)

        summary, chapters = await generate_summary_and_chapters(
            title=video.title,
            chunks=ordered_chunks,
            allow_fallback=True,
        )
        duration = max((c["end_seconds"] for c in ordered_chunks), default=video.duration_seconds)
        updated = await self.update(
            video_id=video_id,
            summary=summary,
            chapters_json=json.dumps(chapters),
            duration_seconds=duration,
        )
        self._complete_operation("generate_summary", started_at)
        return updated

    async def start_background_processing(self, *, video_id: int) -> ServiceResult[Video]:
        """Schedule at most one background processing task for a video."""
        started_at = self._start_operation("start_background_processing")

        async with self._task_lock:
            existing_task = self._background_tasks.get(video_id)
            if existing_task is not None and not existing_task.done():
                async with UnitOfWork(self._session_factory) as uow:
                    video = await self._get_video_or_raise(
                        uow.repository(VideoRepository, Video),
                        video_id,
                    )
                self._complete_operation("start_background_processing", started_at)
                return ServiceResult.ok(video, started_at=started_at)

            async with UnitOfWork(self._session_factory) as uow:
                repo = uow.repository(VideoRepository, Video)
                video = await self._get_video_or_raise(repo, video_id)
                if video.status == STATUS_READY:
                    # Idempotent retry endpoint: never silently reprocess a ready video.
                    self._complete_operation("start_background_processing", started_at)
                    return ServiceResult.ok(video, started_at=started_at)

                video = await repo.update(
                    video_id,
                    status=STATUS_PROCESSING,
                    pipeline_stage="uploaded",
                    pipeline_id=f"video-{video.id}",
                    failure_reason=None,
                )
                await uow.commit()

            async def _runner() -> None:
                try:
                    result = await self.reprocess(video_id=video_id)
                    if not result.success:
                        logger.error(
                            "Background pipeline failed for video_id=%s: %s",
                            video_id,
                            result.error,
                        )
                except asyncio.CancelledError:
                    logger.info("Background pipeline cancelled for video_id=%s.", video_id)
                    raise
                except Exception as exc:  # noqa: BLE001
                    logger.exception("Background pipeline failed for video_id=%s: %s", video_id, exc)
                    try:
                        async with UnitOfWork(self._session_factory) as err_uow:
                            err_repo = err_uow.repository(VideoRepository, Video)
                            await err_repo.mark_failed(video_id, str(exc))
                            await err_repo.update(video_id, pipeline_stage="failed")
                            await err_uow.commit()
                    except Exception:  # noqa: BLE001
                        logger.exception("Failed to mark video_id=%s as failed.", video_id)
                finally:
                    current_task = asyncio.current_task()
                    async with self._task_lock:
                        if self._background_tasks.get(video_id) is current_task:
                            self._background_tasks.pop(video_id, None)

            task = asyncio.create_task(_runner(), name=f"video-pipeline-{video_id}")
            self._background_tasks[video_id] = task

        self._complete_operation("start_background_processing", started_at)
        return ServiceResult.ok(video, started_at=started_at)  # type: ignore[arg-type]

    async def recover_stuck_processing(self) -> int:
        """Mark videos left in processing after a process restart as failed/retryable."""
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(VideoRepository, Video)
            stuck = await repo.list(status=STATUS_PROCESSING, limit=10_000)
            for video in stuck:
                await repo.update(
                    video.id,
                    status=STATUS_FAILED,
                    pipeline_stage="failed",
                    failure_reason="Processing was interrupted by a server restart. Click Retry to resume.",
                )
            if stuck:
                await uow.commit()
            return len(stuck)

    async def shutdown(self) -> None:
        """Cancel in-flight background tasks before dependent services/database stop."""
        async with self._task_lock:
            tasks = list(self._background_tasks.values())
            self._background_tasks.clear()
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await self._pipeline_manager.shutdown()
        await super().shutdown()

    async def fetch(self, *, video_id: int) -> ServiceResult[Video]:
        """Fetch a single video by primary key.

        Args:
            video_id: Primary key of the video to retrieve.

        Returns:
            ServiceResult wrapping the Video record.

        Raises:
            ResourceNotFound: If no video exists with the given ID.
        """
        started_at = self._start_operation("fetch")

        try:
            async with UnitOfWork(self._session_factory) as uow:
                repo = uow.repository(VideoRepository, Video)
                video = await self._get_video_or_raise(repo, video_id)
        except ResourceNotFound:
            raise
        except Exception as exc:  # noqa: BLE001
            self._fail_operation("fetch", started_at, exc)
            raise ExecutionError(f"Failed to fetch video: {exc}", service_name=self.name) from exc

        self._complete_operation("fetch", started_at)
        return ServiceResult.ok(video, started_at=started_at)

    async def update(
        self,
        *,
        video_id: int,
        title: Optional[str] = None,
        description: Optional[str] = None,
        folder_id: Optional[int] = None,
        update_folder: bool = False,
        is_published: Optional[bool] = None,
        duration_seconds: Optional[float] = None,
        summary: Optional[str] = None,
        chapters_json: Optional[str] = None,
        status: Optional[str] = None,
        pipeline_stage: Optional[str] = None,
        failure_reason: Optional[str] = None,
    ) -> ServiceResult[Video]:
        """Update video metadata, folder placement, publication state, or pipeline status."""
        started_at = self._start_operation("update")

        updates: dict[str, Any] = {}
        if title is not None:
            clean_title = title.strip()
            if not clean_title:
                raise ValidationError("title must not be empty.", service_name=self.name)
            updates["title"] = clean_title[:255]
        if description is not None:
            updates["description"] = description.strip() or None
        if is_published is not None:
            updates["is_published"] = bool(is_published)
            updates["published_at"] = datetime.now(timezone.utc) if is_published else None
        if duration_seconds is not None:
            updates["duration_seconds"] = duration_seconds
        if summary is not None:
            updates["summary"] = summary
        if chapters_json is not None:
            updates["chapters_json"] = chapters_json
        if status is not None:
            updates["status"] = status
        if pipeline_stage is not None:
            updates["pipeline_stage"] = pipeline_stage
        if failure_reason is not None:
            updates["failure_reason"] = failure_reason

        if not updates and not update_folder:
            self._fail_operation("update", started_at, ValueError("no fields to update"))
            raise ValidationError("At least one field must be provided to update.", service_name=self.name)

        try:
            async with UnitOfWork(self._session_factory) as uow:
                repo = uow.repository(VideoRepository, Video)
                await self._get_video_or_raise(repo, video_id)
                if update_folder:
                    if folder_id is not None:
                        folder_repo = uow.repository(FolderRepository, Folder)
                        if await folder_repo.find(folder_id) is None:
                            raise ResourceNotFound(
                                f"No folder found with id={folder_id!r}.",
                                service_name=self.name,
                                resource_id=folder_id,
                            )
                    updates["folder_id"] = folder_id

                video = await repo.update(video_id, **updates)
                await uow.commit()
        except (ResourceNotFound, ValidationError):
            raise
        except Exception as exc:  # noqa: BLE001
            self._fail_operation("update", started_at, exc)
            raise ExecutionError(f"Failed to update video: {exc}", service_name=self.name) from exc

        self._complete_operation("update", started_at)
        return ServiceResult.ok(video, started_at=started_at)

    async def cancel(self, *, video_id: int) -> OperationResult:
        """Cancel an in-progress video pipeline and persist the cancelled state."""
        started_at = self._start_operation("cancel")
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(VideoRepository, Video)
            video = await self._get_video_or_raise(repo, video_id)

        if video.status != STATUS_PROCESSING:
            duration_ms = self._fail_operation("cancel", started_at, ValueError("video is not processing"))
            return OperationResult(
                operation="cancel",
                success=False,
                message="Video is not currently processing.",
                execution_state=ExecutionState.FAILED,
                duration_ms=duration_ms,
            )

        await self._cancel_background_task(video_id)
        if video.pipeline_id:
            try:
                await self._pipeline_manager.cancel_pipeline(video.pipeline_id)
            except PipelineError as exc:
                # A restart can leave a DB processing record without an in-memory pipeline.
                logger.info("Pipeline %s was unavailable during cancellation: %s", video.pipeline_id, exc)

        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(VideoRepository, Video)
            latest_video = await self._get_video_or_raise(repo, video_id)
            if latest_video.status == STATUS_READY:
                duration_ms = self._fail_operation(
                    "cancel",
                    started_at,
                    ValueError("video completed before cancellation was applied"),
                )
                return OperationResult(
                    operation="cancel",
                    success=False,
                    message="Video processing completed before the cancellation took effect.",
                    execution_state=ExecutionState.FAILED,
                    duration_ms=duration_ms,
                )
            await repo.update(
                video_id,
                status=STATUS_CANCELLED,
                pipeline_stage="cancelled",
                failure_reason=None,
            )
            await uow.commit()

        duration_ms = self._complete_operation("cancel", started_at)
        return OperationResult(
            operation="cancel",
            success=True,
            message=f"Video {video_id} cancelled.",
            execution_state=ExecutionState.CANCELLED,
            duration_ms=duration_ms,
        )

    async def retry(self, *, video_id: int) -> ServiceResult[Video]:
        """Retry processing without holding a database session across pipeline execution."""
        async with UnitOfWork(self._session_factory) as uow:
            repo = uow.repository(VideoRepository, Video)
            await self._get_video_or_raise(repo, video_id)
        return await self.reprocess(video_id=video_id)
