"""Transcript request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel

__all__ = ["TranscriptGenerateRequest", "TranscriptResponse"]


class TranscriptGenerateRequest(BaseModel):
    """Request body for generating a video's transcript."""

    video_id: int
    file_path: str = Field(description="Server-local path of the video's media file to transcribe.")
    language: Optional[str] = Field(default=None, description="Source language code, if known.")
    task: Optional[str] = Field(default=None, description="Whisper task: 'transcribe' or 'translate'.")
    model_size: Optional[str] = Field(default=None, description="Whisper model size override.")
    regenerate: bool = Field(default=False, description="Delete and regenerate an existing transcript.")


class TranscriptResponse(ORMModel):
    """A video's transcript record."""

    id: int
    video_id: int
    language: str
    full_text: str
    output_path: Optional[str]
    created_at: datetime
