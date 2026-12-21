"""Spaced-repetition flashcard review routes."""

from __future__ import annotations

from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_review_service, require_owner
from app.database.models.user import User
from app.schemas.review import (
    DayReviewStatsResponse,
    PendingReviewResponse,
    ReviewCardResponse,
    ReviewStatsResponse,
)
from app.services import ReviewService

__all__ = ["router"]

router = APIRouter(prefix="/reviews", tags=["Reviews"])


@router.get(
    "/due",
    response_model=list[ReviewCardResponse],
    summary="Fetch cards due for review",
)
async def get_due_cards(
    review_service: Annotated[ReviewService, Depends(get_review_service)],
    _current_user: Annotated[User, Depends(require_owner)],
    day: Annotated[Optional[int], Query(description="Restrict to a specific course day.")] = None,
    show_all: Annotated[bool, Query(description="Return up to 50 cards instead of the default 20.")] = False,
) -> list[ReviewCardResponse]:
    """Fetch the flashcards currently due for review.

    Args:
        review_service: The ready review service.
        _current_user: The authenticated caller.
        day: Optional course day to restrict to.
        show_all: Whether to return the larger result set.

    Returns:
        The due cards, in priority order.
    """
    result = await review_service.schedule(day=day, show_all=show_all)
    return [
        ReviewCardResponse(
            card_id=card.card_id,
            front=card.front,
            back=card.back,
            card_type=card.card_type,
            difficulty=card.difficulty,
            source=card.source,
            status=card.status,
        )
        for card in result.data
    ]


@router.get(
    "/pending",
    response_model=PendingReviewResponse,
    summary="Count cards pending review",
)
async def get_pending_count(
    review_service: Annotated[ReviewService, Depends(get_review_service)],
    _current_user: Annotated[User, Depends(require_owner)],
    day: Annotated[Optional[int], Query(description="Restrict the count to a specific course day.")] = None,
) -> PendingReviewResponse:
    """Count flashcards currently pending (due) for review.

    Args:
        review_service: The ready review service.
        _current_user: The authenticated caller.
        day: Optional course day to restrict the count to.

    Returns:
        The number of cards currently due.
    """
    result = await review_service.pending(day=day)
    return PendingReviewResponse(day=day, pending_count=result.data)


@router.get(
    "/stats",
    response_model=ReviewStatsResponse,
    summary="Fetch overall review/mastery statistics",
)
async def get_review_stats(
    review_service: Annotated[ReviewService, Depends(get_review_service)],
    _current_user: Annotated[User, Depends(require_owner)],
) -> ReviewStatsResponse:
    """Fetch overall flashcard review and mastery statistics.

    Args:
        review_service: The ready review service.
        _current_user: The authenticated caller.

    Returns:
        Aggregate and per-source review statistics.
    """
    result = await review_service.stats()
    stats = result.data
    return ReviewStatsResponse(
        total_cards=stats.total_cards,
        new_cards=stats.new_cards,
        learning_cards=stats.learning_cards,
        mastered_cards=stats.mastered_cards,
        due_now_cards=stats.due_now_cards,
        by_source=[
            DayReviewStatsResponse(source=entry.source, total_cards=entry.total_cards, mastered_cards=entry.mastered_cards)
            for entry in stats.by_source
        ],
    )
