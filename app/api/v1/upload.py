"""Owner-only streaming video upload endpoint with extension and signature validation."""

from __future__ import annotations

import re
import tempfile
import uuid
from pathlib import Path
from typing import Annotated, Optional

import aiofiles
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status

from app.api.rate_limit import rate_limit
from app.api.dependencies import get_video_service, require_owner
from app.config import get_settings
from app.config.constants import ALLOWED_VIDEO_EXTENSIONS
from app.database.models.user import User
from app.schemas.video import VideoResponse
from app.services import VideoService

__all__ = ["router"]

router = APIRouter(tags=["Videos"])

CHUNK_SIZE = 1024 * 1024  # 1 MB streaming buffer
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._\- ]+")


def _sanitize_filename(raw_name: Optional[str]) -> str:
    base = Path((raw_name or "upload.mp4").replace("\\", "/")).name
    base = _SAFE_FILENAME_RE.sub("_", base).strip(" ._")
    if not base:
        base = "upload.mp4"
    return base[:200]


def _validate_video_magic(header: bytes, suffix: str) -> bool:
    """Best-effort magic byte validation to prevent disguised non-video uploads."""
    if len(header) < 8:
        return False
    if suffix in {".mp4", ".mov"}:
        # ISO BMFF containers carry 'ftyp' at bytes 4..8 (allow leading zeros edge case)
        return b"ftyp" in header[:32] or b"moov" in header[:32]
    if suffix == ".mkv":
        return header[:4] == b"\x1a\x45\xdf\xa3"
    if suffix == ".avi":
        return header[:4] == b"RIFF" and header[8:12] == b"AVI "
    return False


@router.post(
    "/videos/upload",
    dependencies=[Depends(rate_limit("owner_heavy", limit_attr="rate_limit_owner_heavy_per_minute"))],
    response_model=VideoResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a video (owner only)",
    description="Streams a video file safely to storage, creates its DB record, and optionally triggers async processing.",
)
async def upload_video(
    video_service: Annotated[VideoService, Depends(get_video_service)],
    current_user: Annotated[User, Depends(require_owner)],
    file: Annotated[UploadFile, File(description="The video file to upload (MP4, MKV, MOV, AVI).")],
    folder_id: Annotated[Optional[int], Form(description="Destination folder id, if any.")] = None,
    course_id: Annotated[Optional[int], Form(description="Optional course id.")] = None,
    title: Annotated[Optional[str], Form(description="Optional display title.")] = None,
    description: Annotated[Optional[str], Form(description="Optional short description.")] = None,
    auto_process: Annotated[bool, Form(description="Start async processing immediately after upload.")] = True,
) -> VideoResponse:
    settings = get_settings()
    max_bytes = settings.pipeline.max_upload_size_mb * 1024 * 1024

    safe_name = _sanitize_filename(file.filename)
    suffix = Path(safe_name).suffix.lower()
    if suffix not in ALLOWED_VIDEO_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file extension '{suffix}'. Allowed: {sorted(ALLOWED_VIDEO_EXTENSIONS)}.",
        )

    content_length = file.headers.get("content-length") if file.headers else None
    if content_length:
        try:
            if int(content_length) > max_bytes:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail=f"Upload exceeds the maximum size of {settings.pipeline.max_upload_size_mb}MB.",
                )
        except ValueError:
            pass

    temp_dir = Path(tempfile.gettempdir()) / "edunotes_uploads"
    temp_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp_path = temp_dir / f"upload_{uuid.uuid4().hex}{suffix}"

    total_size = 0
    first_chunk = b""
    try:
        async with aiofiles.open(temp_path, "wb") as out_file:
            while chunk := await file.read(CHUNK_SIZE):
                if not first_chunk:
                    first_chunk = chunk[:64]
                total_size += len(chunk)
                if total_size > max_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail=f"Upload exceeds the maximum size of {settings.pipeline.max_upload_size_mb}MB.",
                    )
                await out_file.write(chunk)

        if total_size == 0:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Uploaded file is empty.")

        if not _validate_video_magic(first_chunk, suffix):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File content does not match a valid video format.",
            )

        result = await video_service.upload(
            filename=safe_name,
            title=title,
            description=description,
            data=temp_path,
            folder_id=folder_id,
            course_id=course_id,
            owner_id=current_user.id,
            content_type=file.content_type or "video/mp4",
        )
        video = result.data
        if auto_process and video is not None:
            proc_result = await video_service.start_background_processing(video_id=video.id)
            video = proc_result.data or video
        return VideoResponse.from_video(video)
    finally:
        temp_path.unlink(missing_ok=True)
