"""Folder request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

__all__ = [
    "FolderCreateRequest",
    "FolderUpdateRequest",
    "FolderResponse",
    "FolderListResponse",
]


class FolderCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: Optional[str] = Field(default=None, max_length=2000)
    parent_id: Optional[int] = Field(default=None)


class FolderUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    description: Optional[str] = Field(default=None, max_length=2000)
    parent_id: Optional[int] = Field(default=None)


class FolderResponse(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    parent_id: Optional[int] = None
    video_count: int = 0
    published_video_count: int = 0
    created_at: datetime
    updated_at: datetime


class FolderListResponse(BaseModel):
    items: list[FolderResponse]
