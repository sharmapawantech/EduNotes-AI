"""Course request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel

__all__ = [
    "CourseCreateRequest",
    "CourseUpdateRequest",
    "CourseResponse",
    "CourseListResponse",
    "CourseStatisticsResponse",
]


class CourseCreateRequest(BaseModel):
    """Request body for creating a course."""

    name: str = Field(min_length=1, max_length=255)
    description: Optional[str] = None
    owner_id: Optional[int] = None


class CourseUpdateRequest(BaseModel):
    """Request body for updating a course's metadata."""

    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    description: Optional[str] = None


class CourseResponse(ORMModel):
    """A single course record."""

    id: int
    name: str
    description: Optional[str]
    owner_id: Optional[int]
    created_at: datetime
    updated_at: datetime


class CourseListResponse(BaseModel):
    """A page of courses."""

    items: list[CourseResponse]


class CourseStatisticsResponse(BaseModel):
    """Aggregate video counts for a single course."""

    course_id: int
    video_count: int
    ready_count: int
    failed_count: int
