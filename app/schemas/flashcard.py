"""Flashcard request/response schemas."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

__all__ = [
    "FlashcardGenerateRequest",
    "FlashcardResponse",
    "FlashcardGenerateResponse",
]


class FlashcardGenerateRequest(BaseModel):
    """Request body for generating flashcards."""

    day: Optional[int] = Field(default=None, ge=1)
    video_number: Optional[int] = Field(default=None, ge=1)
    force: bool = Field(default=False, description="Regenerate flashcards for chunks that already have some.")


class FlashcardResponse(BaseModel):
    """A single generated flashcard."""

    card_id: Optional[int]
    front: str
    back: str
    card_type: str
    difficulty: str
    source: str


class FlashcardGenerateResponse(BaseModel):
    """Outcome of a flashcard-generation request."""

    cards: list[FlashcardResponse]
    processed_file_count: int
    skipped_file_count: int
