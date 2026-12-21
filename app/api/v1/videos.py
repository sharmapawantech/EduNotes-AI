"""Video lifecycle, management, publishing, and range-streaming routes."""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse

from app.api.auth import create_stream_token, decode_stream_token
from app.api.rate_limit import rate_limit
from app.api.dependencies import (
    get_optional_user,
    get_pipeline_service,
    get_study_material_service,
    get_video_service,
    require_owner,
)
from app.config import get_settings
from app.config.constants import StorageBackend, UserRole
from app.database.models.user import User
from app.schemas.common import MessageResponse
from app.schemas.video import (
    StreamTokenResponse,
    StudyMaterialOutcomeResponse,
    StudyMaterialsRequest,
    StudyMaterialsResponse,
    TranscriptSegmentItem,
    TranscriptSegmentsResponse,
    VideoListResponse,
    VideoResponse,
    VideoStatusResponse,
    VideoUpdateRequest,
)
from app.services import PipelineService, ResourceNotFound, StudyMaterialService, VideoService

__all__ = ["router"]

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/videos", tags=["Videos"])

STREAM_CHUNK_SIZE = 256 * 1024  # 256 KB streaming chunks


def _is_owner(user: Optional[User]) -> bool:
    return user is not None and user.role == UserRole.ADMIN.value


@router.get(
    "",
    response_model=VideoListResponse,
    summary="List all videos with search, folder/status/publish filters (owner only)",
)
async def list_videos(
    video_service: Annotated[VideoService, Depends(get_video_service)],
    _owner: Annotated[User, Depends(require_owner)],
    course_id: Annotated[Optional[int], Query()] = None,
    folder_id: Annotated[Optional[int], Query()] = None,
    unfiled: Annotated[bool, Query(description="Only list videos not assigned to a folder.")] = False,
    status_filter: Annotated[Optional[str], Query(alias="status")] = None,
    is_published: Annotated[Optional[bool], Query()] = None,
    search: Annotated[Optional[str], Query(max_length=200)] = None,
    sort: Annotated[str, Query(pattern="^(newest|oldest|title|title_desc|published)$")] = "newest",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
) -> VideoListResponse:
    result = await video_service.list_filtered(
        course_id=course_id,
        folder_id=folder_id,
        unfiled_only=unfiled,
        status=status_filter,
        is_published=is_published,
        search=search,
        sort=sort,
        page=page,
        page_size=page_size,
    )
    items, total = result.data  # type: ignore[misc]
    return VideoListResponse(
        items=[VideoResponse.from_video(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/{video_id}",
    response_model=VideoResponse,
    summary="Fetch a video (owner only)",
)
async def get_video(
    video_id: int,
    video_service: Annotated[VideoService, Depends(get_video_service)],
    _owner: Annotated[User, Depends(require_owner)],
) -> VideoResponse:
    result = await video_service.fetch(video_id=video_id)
    return VideoResponse.from_video(result.data)


@router.patch(
    "/{video_id}",
    response_model=VideoResponse,
    summary="Rename, edit description, move folder, or publish/unpublish (owner only)",
)
async def update_video(
    video_id: int,
    payload: VideoUpdateRequest,
    video_service: Annotated[VideoService, Depends(get_video_service)],
    _owner: Annotated[User, Depends(require_owner)],
) -> VideoResponse:
    fields_set = payload.model_fields_set
    result = await video_service.update(
        video_id=video_id,
        title=payload.title if "title" in fields_set else None,
        description=payload.description if "description" in fields_set else None,
        folder_id=payload.folder_id if "folder_id" in fields_set else None,
        update_folder=("folder_id" in fields_set),
        is_published=payload.is_published if "is_published" in fields_set else None,
    )
    return VideoResponse.from_video(result.data)


@router.post(
    "/{video_id}/publish",
    response_model=VideoResponse,
    summary="Publish a video so public visitors can access it (owner only)",
)
async def publish_video(
    video_id: int,
    video_service: Annotated[VideoService, Depends(get_video_service)],
    _owner: Annotated[User, Depends(require_owner)],
) -> VideoResponse:
    result = await video_service.update(video_id=video_id, is_published=True)
    return VideoResponse.from_video(result.data)


@router.post(
    "/{video_id}/unpublish",
    response_model=VideoResponse,
    summary="Unpublish a video to make it private again (owner only)",
)
async def unpublish_video(
    video_id: int,
    video_service: Annotated[VideoService, Depends(get_video_service)],
    _owner: Annotated[User, Depends(require_owner)],
) -> VideoResponse:
    result = await video_service.update(video_id=video_id, is_published=False)
    return VideoResponse.from_video(result.data)


@router.post(
    "/{video_id}/summary",
    dependencies=[Depends(rate_limit("owner_heavy", limit_attr="rate_limit_owner_heavy_per_minute"))],
    response_model=VideoResponse,
    summary="Generate or regenerate AI summary and chapters (owner only)",
)
async def generate_video_summary(
    video_id: int,
    video_service: Annotated[VideoService, Depends(get_video_service)],
    _owner: Annotated[User, Depends(require_owner)],
) -> VideoResponse:
    result = await video_service.generate_summary(video_id=video_id)
    return VideoResponse.from_video(result.data)


@router.post(
    "/{video_id}/study-materials",
    dependencies=[Depends(rate_limit("owner_heavy", limit_attr="rate_limit_owner_heavy_per_minute"))],
    response_model=StudyMaterialsResponse,
    summary="Generate or regenerate a video's quiz and flashcards (owner only)",
    description="Runs ONLY quiz/flashcard generation — no re-transcription, no FAISS rebuild. "
    "Existing material is reused unless force=true, in which case only this video's quiz/cards "
    "are replaced (atomically; a failed regeneration keeps the old material). Each kind's real "
    "outcome, including the failure reason, is returned and stored on the video.",
)
async def generate_study_materials(
    video_id: int,
    study_service: Annotated[StudyMaterialService, Depends(get_study_material_service)],
    _owner: Annotated[User, Depends(require_owner)],
    payload: StudyMaterialsRequest | None = None,
) -> StudyMaterialsResponse:
    payload = payload or StudyMaterialsRequest()
    result = await study_service.generate(
        video_id=video_id, force=payload.force, quiz=payload.quiz, flashcards=payload.flashcards
    )
    data = result.data

    def _outcome(o):  # type: ignore[no-untyped-def]
        if o is None:
            return None
        return StudyMaterialOutcomeResponse(status=o.status, reused=o.reused, count=o.count, error=o.error)

    return StudyMaterialsResponse(
        video_id=video_id,
        success=data.all_ready,
        quiz=_outcome(data.quiz),
        flashcards=_outcome(data.flashcards),
    )


@router.get(
    "/{video_id}/transcript",
    response_model=TranscriptSegmentsResponse,
    summary="Fetch timestamped transcript (owner only for unpublished)",
)
async def get_video_transcript(
    video_id: int,
    video_service: Annotated[VideoService, Depends(get_video_service)],
    _owner: Annotated[User, Depends(require_owner)],
) -> TranscriptSegmentsResponse:
    result = await video_service.get_transcript_segments(video_id=video_id)
    data = result.data or {}
    return TranscriptSegmentsResponse(
        video_id=video_id,
        language=str(data.get("language") or "en"),
        full_text=str(data.get("full_text") or ""),
        segments=[
            TranscriptSegmentItem(start=float(s["start"]), end=float(s["end"]), text=str(s["text"]))
            for s in data.get("segments", [])
        ],
    )


@router.get(
    "/{video_id}/stream-token",
    response_model=StreamTokenResponse,
    summary="Issue a short-lived signed URL for owner preview of an unpublished video",
)
async def issue_stream_token(
    video_id: int,
    video_service: Annotated[VideoService, Depends(get_video_service)],
    owner: Annotated[User, Depends(require_owner)],
) -> StreamTokenResponse:
    await video_service.fetch(video_id=video_id)
    settings = get_settings()
    token = create_stream_token(user_id=owner.id, video_id=video_id, settings=settings)
    return StreamTokenResponse(
        video_id=video_id,
        stream_url=f"{settings.application.api_prefix}/videos/stream/{video_id}?token={token}",
        expires_in_minutes=settings.security.stream_token_expire_minutes,
    )


@router.delete(
    "/{video_id}",
    response_model=MessageResponse,
    summary="Delete a video safely (owner only)",
)
async def delete_video(
    video_id: int,
    video_service: Annotated[VideoService, Depends(get_video_service)],
    _owner: Annotated[User, Depends(require_owner)],
) -> MessageResponse:
    result = await video_service.delete(video_id=video_id)
    return MessageResponse(
        success=result.success,
        message=result.message,
        operation=result.operation,
        duration_ms=result.duration_ms,
    )


@router.post(
    "/{video_id}/retry",
    dependencies=[Depends(rate_limit("owner_heavy", limit_attr="rate_limit_owner_heavy_per_minute"))],
    response_model=VideoResponse,
    summary="Retry or start async processing (owner only)",
)
async def retry_video(
    video_id: int,
    video_service: Annotated[VideoService, Depends(get_video_service)],
    _owner: Annotated[User, Depends(require_owner)],
) -> VideoResponse:
    result = await video_service.start_background_processing(video_id=video_id)
    return VideoResponse.from_video(result.data)


@router.post(
    "/{video_id}/cancel",
    response_model=MessageResponse,
    summary="Cancel in-progress processing (owner only)",
)
async def cancel_video(
    video_id: int,
    video_service: Annotated[VideoService, Depends(get_video_service)],
    _owner: Annotated[User, Depends(require_owner)],
) -> MessageResponse:
    result = await video_service.cancel(video_id=video_id)
    return MessageResponse(
        success=result.success,
        message=result.message,
        operation=result.operation,
        duration_ms=result.duration_ms,
    )


@router.get(
    "/{video_id}/status",
    response_model=VideoStatusResponse,
    summary="Fetch processing status (owner only)",
)
async def get_video_status(
    video_id: int,
    video_service: Annotated[VideoService, Depends(get_video_service)],
    _owner: Annotated[User, Depends(require_owner)],
) -> VideoStatusResponse:
    result = await video_service.status(video_id=video_id)
    snapshot = result.data
    progress = snapshot.pipeline_progress
    return VideoStatusResponse(
        video_id=snapshot.video_id,
        status=snapshot.status,
        pipeline_id=snapshot.pipeline_id,
        pipeline_state=progress.current_state.value if progress else None,
        percent_complete=progress.percent_complete if progress else None,
        failure_reason=snapshot.failure_reason,
    )


@router.get(
    "/stream/{video_id}",
    summary="Stream video with HTTP Range support (chunked, memory-safe)",
    description="Published videos stream publicly. Unpublished videos require owner JWT or a short-lived signed stream token.",
)
async def stream_video(
    video_id: int,
    request: Request,
    video_service: Annotated[VideoService, Depends(get_video_service)],
    current_user: Annotated[Optional[User], Depends(get_optional_user)],
    token: Annotated[Optional[str], Query(description="Short-lived owner preview token for unpublished videos.")] = None,
) -> StreamingResponse:
    try:
        result = await video_service.fetch(video_id=video_id)
    except ResourceNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found.") from exc
    video = result.data
    if video is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found.")

    if not video.is_published:
        authorized = _is_owner(current_user)
        if not authorized and token:
            decode_stream_token(token, expected_video_id=video_id)
            authorized = True
        if not authorized:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found.")

    if not video.object_key:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video file not found.")

    storage = video_service._storage
    file_exists = await storage.exists(video.object_key)
    if not file_exists:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video file not found in storage.")

    listing = await storage.list_objects(prefix=video.object_key, max_results=10)
    matched = next((obj for obj in listing.objects if obj.key == video.object_key), None)
    if matched is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video file not found.")

    file_size = matched.size_bytes
    if file_size <= 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video file is empty.")

    range_header = request.headers.get("range")
    start = 0
    end = file_size - 1
    status_code = 200

    if range_header and range_header.startswith("bytes="):
        try:
            range_str = range_header.removeprefix("bytes=").split(",")[0].strip()
            left, right = range_str.split("-", 1)
            start = int(left) if left else 0
            end = int(right) if right else file_size - 1
            status_code = 206
        except (ValueError, IndexError):
            start, end, status_code = 0, file_size - 1, 200

    start = max(0, min(start, file_size - 1))
    end = max(start, min(end, file_size - 1))
    content_length = end - start + 1

    # Stream in fixed-size chunks directly from disk on local storage (prevents RAM spikes!)
    is_local = getattr(storage, "backend", None) == StorageBackend.LOCAL and hasattr(storage, "_resolve")
    if is_local:
        local_path: Path = storage._resolve(video.object_key)  # noqa: SLF001

        def _iter_local():
            remaining = content_length
            with open(local_path, "rb") as fh:
                fh.seek(start)
                while remaining > 0:
                    data = fh.read(min(STREAM_CHUNK_SIZE, remaining))
                    if not data:
                        break
                    remaining -= len(data)
                    yield data

        body_iter = _iter_local()
    else:
        async def _iter_remote():
            pos = start
            while pos <= end:
                chunk_end = min(pos + STREAM_CHUNK_SIZE - 1, end)
                chunk_result = await storage.download_range(video.object_key, start=pos, end=chunk_end)
                if not chunk_result.data:
                    break
                yield chunk_result.data
                pos = chunk_end + 1

        body_iter = _iter_remote()

    ext = Path(video.object_key).suffix.lower()
    media_type = {
        ".mp4": "video/mp4",
        ".mov": "video/quicktime",
        ".mkv": "video/x-matroska",
        ".avi": "video/x-msvideo",
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".m4a": "audio/mp4",
    }.get(ext, "video/mp4")

    headers = {
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Accept-Ranges": "bytes",
        "Content-Length": str(content_length),
        "Cache-Control": "public, max-age=3600" if video.is_published else "private, no-store",
    }

    return StreamingResponse(body_iter, status_code=status_code, headers=headers, media_type=media_type)


_YOUTUBE_HOSTS = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be", "www.youtu.be"})


def is_allowed_youtube_url(raw: str) -> bool:
    """Accept only plain https YouTube links (blocks SSRF via arbitrary hosts/schemes)."""
    from urllib.parse import urlsplit

    try:
        parts = urlsplit(raw.strip())
    except ValueError:
        return False
    if parts.scheme != "https" or parts.username or parts.password or parts.port not in (None, 443):
        return False
    return (parts.hostname or "").lower() in _YOUTUBE_HOSTS


@router.post(
    "/youtube",
    dependencies=[Depends(rate_limit("owner_heavy", limit_attr="rate_limit_owner_heavy_per_minute"))],
    response_model=VideoResponse,
    summary="Ingest YouTube video (owner only)",
)
async def ingest_youtube(
    youtube_url: Annotated[str, Query(description="YouTube video URL.")],
    video_service: Annotated[VideoService, Depends(get_video_service)],
    _pipeline_service: Annotated[PipelineService, Depends(get_pipeline_service)],
    current_user: Annotated[User, Depends(require_owner)],
    folder_id: Annotated[Optional[int], Query()] = None,
) -> VideoResponse:
    import asyncio

    if not is_allowed_youtube_url(youtube_url):
        raise HTTPException(
            status_code=400,
            detail="Only https://youtube.com/watch?v=..., https://youtu.be/... and YouTube Shorts links are accepted.",
        )
    from legacy_ai.youtube_ingest import download_youtube_video

    settings = get_settings()
    max_bytes = settings.pipeline.max_upload_size_mb * 1024 * 1024

    with tempfile.TemporaryDirectory(prefix="edunotes_yt_") as temp_dir_str:
        temp_dir = Path(temp_dir_str)
        try:
            if asyncio.iscoroutinefunction(download_youtube_video):
                video_path = await download_youtube_video(youtube_url, temp_dir)
            else:
                dl = await asyncio.to_thread(download_youtube_video, youtube_url, temp_dir)
                video_path = await dl if asyncio.iscoroutine(dl) else dl
        except Exception as exc:
            logger.warning("YouTube ingest failed: %s", exc)
            raise HTTPException(status_code=400, detail="Could not download that YouTube video.") from exc

        video_path = Path(video_path)
        if not video_path.is_file():
            raise HTTPException(status_code=400, detail="Downloaded media file was not found.")
        if video_path.stat().st_size > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"Downloaded audio exceeds the maximum size of {settings.pipeline.max_upload_size_mb}MB.",
            )

        upload_result = await video_service.upload(
            filename=video_path.name,
            data=video_path,
            folder_id=folder_id,
            owner_id=current_user.id,
        )
        video = upload_result.data
        if video is not None:
            proc_result = await video_service.start_background_processing(video_id=video.id)
            video = proc_result.data or video
        return VideoResponse.from_video(video)
