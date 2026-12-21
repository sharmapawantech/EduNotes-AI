"""Video request/response schemas."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel

__all__ = [
    "ChapterItem",
    "VideoResponse",
    "PublicVideoResponse",
    "VideoUpdateRequest",
    "VideoListResponse",
    "PublicVideoListResponse",
    "VideoStatusResponse",
    "VideoUploadForm",
    "TranscriptSegmentItem",
    "TranscriptSegmentsResponse",
    "DashboardStatsResponse",
    "StreamTokenResponse",
    "StudyMaterialsRequest",
    "StudyMaterialOutcomeResponse",
    "StudyMaterialsResponse",
]


class ChapterItem(BaseModel):
    title: str
    start_seconds: float
    end_seconds: float
    description: str = ""


def parse_chapters_json(raw: Optional[str]) -> list[ChapterItem]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if not isinstance(parsed, list):
            return []
        out: list[ChapterItem] = []
        for item in parsed:
            if isinstance(item, dict) and "title" in item:
                out.append(
                    ChapterItem(
                        title=str(item["title"]),
                        start_seconds=float(item.get("start_seconds") or 0.0),
                        end_seconds=float(item.get("end_seconds") or 0.0),
                        description=str(item.get("description") or ""),
                    )
                )
        return out
    except Exception:  # noqa: BLE001
        return []


class VideoResponse(ORMModel):
    """Owner-facing video tracking record."""

    id: int
    filename: str
    title: str
    description: Optional[str] = None
    course_id: Optional[int] = None
    folder_id: Optional[int] = None
    is_published: bool = False
    published_at: Optional[datetime] = None
    duration_seconds: Optional[float] = None
    summary: Optional[str] = None
    chapters_json: Optional[str] = None
    status: str
    pipeline_stage: Optional[str] = None
    pipeline_id: Optional[str] = None
    failure_reason: Optional[str] = None
    quiz_status: Optional[str] = Field(default=None, description="ready | failed | null (not generated yet).")
    flashcards_status: Optional[str] = Field(default=None, description="ready | failed | null (not generated yet).")
    study_materials_error: Optional[str] = Field(
        default=None, description="Why the last quiz/flashcard generation failed, if it did."
    )
    created_at: datetime
    updated_at: datetime
    chapters: list[ChapterItem] = Field(default_factory=list)

    @classmethod
    def from_video(cls, video: Any) -> "VideoResponse":
        base = cls.model_validate(video)
        return base.model_copy(update={"chapters": parse_chapters_json(getattr(video, "chapters_json", None))})


class PublicVideoResponse(BaseModel):
    """Sanitized public representation of a published video (no internal paths/errors)."""

    id: int
    title: str
    description: Optional[str] = None
    folder_id: Optional[int] = None
    folder_name: Optional[str] = None
    duration_seconds: Optional[float] = None
    summary: Optional[str] = None
    chapters: list[ChapterItem] = Field(default_factory=list)
    is_published: bool = True
    published_at: Optional[datetime] = None
    created_at: datetime
    status: str


class VideoUpdateRequest(BaseModel):
    """Owner request to rename, edit description, move folder, or publish/unpublish."""

    title: Optional[str] = Field(default=None, min_length=1, max_length=255)
    description: Optional[str] = Field(default=None, max_length=4000)
    folder_id: Optional[int] = Field(default=None)
    is_published: Optional[bool] = Field(default=None)


class VideoListResponse(BaseModel):
    """A page of videos."""

    items: list[VideoResponse]
    total: int
    page: int
    page_size: int


class PublicVideoListResponse(BaseModel):
    """A page of published videos."""

    items: list[PublicVideoResponse]
    total: int
    page: int
    page_size: int


class VideoStatusResponse(BaseModel):
    """Combined database + pipeline status for a video."""

    video_id: int
    status: str
    pipeline_id: Optional[str]
    pipeline_state: Optional[str] = Field(default=None, description="Pipeline's current execution state.")
    percent_complete: Optional[float] = None
    failure_reason: Optional[str]


class TranscriptSegmentItem(BaseModel):
    start: float
    end: float
    text: str


class TranscriptSegmentsResponse(BaseModel):
    video_id: int
    language: str
    full_text: str
    segments: list[TranscriptSegmentItem]


class DashboardStatsResponse(BaseModel):
    total_videos: int
    total_folders: int
    published_videos: int
    unpublished_videos: int
    processing_videos: int
    ready_videos: int
    failed_videos: int
    recent_videos: list[VideoResponse]


class StreamTokenResponse(BaseModel):
    video_id: int
    stream_url: str
    expires_in_minutes: int


class VideoUploadForm(BaseModel):
    """Documented shape of the multipart upload form (for OpenAPI only)."""

    folder_id: Optional[int] = Field(default=None, description="Destination folder id, if any.")
    course_id: Optional[int] = Field(default=None, description="Owning course id, if any.")
    title: Optional[str] = Field(default=None, description="Optional human-readable title.")


class StudyMaterialsRequest(BaseModel):
    """Owner request to (re)generate a video's quiz and/or flashcards."""

    force: bool = Field(
        default=False,
        description="Replace existing material for THIS video. When false, existing material is reused.",
    )
    quiz: bool = Field(default=True, description="Generate the quiz.")
    flashcards: bool = Field(default=True, description="Generate the flashcards.")


class StudyMaterialOutcomeResponse(BaseModel):
    """What happened for one kind of study material."""

    status: str = Field(description="ready | failed")
    reused: bool = False
    count: int = 0
    error: Optional[str] = None


class StudyMaterialsResponse(BaseModel):
    """Per-kind outcome of a study-material generation run."""

    video_id: int
    success: bool
    quiz: Optional[StudyMaterialOutcomeResponse] = None
    flashcards: Optional[StudyMaterialOutcomeResponse] = None
