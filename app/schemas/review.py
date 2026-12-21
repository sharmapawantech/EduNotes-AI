"""Spaced-repetition review request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

__all__ = [
    "ReviewGradeRequest",
    "FlashcardReviewRequest",
    "ReviewCardResponse",
    "ReviewOutcomeResponse",
    "ReviewStatsResponse",
    "DayReviewStatsResponse",
    "PendingReviewResponse",
]


class ReviewGradeRequest(BaseModel):
    """Self-assessed recall grade submitted for a reviewed flashcard."""

    grade: str = Field(description="One of 'again', 'hard', 'easy'.")


class FlashcardReviewRequest(BaseModel):
    """Request body for POST /flashcards/review."""

    card_id: int
    grade: str = Field(description="One of 'again', 'hard', 'easy'.")


class ReviewCardResponse(BaseModel):
    """A single flashcard due for review."""

    card_id: int
    front: str
    back: str
    card_type: str
    difficulty: str
    source: str
    status: str


class ReviewOutcomeResponse(BaseModel):
    """Outcome of recording a single flashcard review."""

    card_id: int
    grade: str
    new_status: str
    next_review_at: datetime


class DayReviewStatsResponse(BaseModel):
    """Per-source-video review progress."""

    source: str
    total_cards: int
    mastered_cards: int


class ReviewStatsResponse(BaseModel):
    """Overall flashcard review/mastery statistics."""

    total_cards: int
    new_cards: int
    learning_cards: int
    mastered_cards: int
    due_now_cards: int
    by_source: list[DayReviewStatsResponse]


class PendingReviewResponse(BaseModel):
    """Number of flashcards currently pending review."""

    day: Optional[int]
    pending_count: int
