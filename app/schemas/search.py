"""Schemas for global knowledge search across the published library."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

__all__ = ["SearchExcerpt", "SearchResultItem", "SearchResponse"]


class SearchExcerpt(BaseModel):
    """A transcript passage that matched the search, with its timestamp."""

    text: str
    start_seconds: float
    end_seconds: float
    score: float = Field(description="Cosine similarity between the query and the passage (0..1).")


class SearchResultItem(BaseModel):
    """One published video that matched the query."""

    video_id: int
    title: str
    description: Optional[str] = None
    folder_id: Optional[int] = None
    folder_name: Optional[str] = None
    duration_seconds: Optional[float] = None
    match_type: str = Field(description="title | description | transcript (combinations joined with '+').")
    score: float
    excerpts: list[SearchExcerpt] = Field(default_factory=list)


class SearchResponse(BaseModel):
    """Search results grouped by video, with per-video source attribution."""

    query: str
    total: int
    results: list[SearchResultItem]
    semantic_available: bool = Field(
        description="False when the transcript index could not be searched (title/description matches only)."
    )
