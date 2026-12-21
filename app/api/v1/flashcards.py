"""Flashcard routes."""

from __future__ import annotations

from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Query

from app.api.rate_limit import rate_limit
from app.api.dependencies import get_flashcard_service, get_review_service, require_owner
from app.database.models.user import User
from app.gateways import ReviewGrade
from app.schemas.flashcard import FlashcardGenerateRequest, FlashcardGenerateResponse, FlashcardResponse
from app.schemas.review import (
    DayReviewStatsResponse,
    FlashcardReviewRequest,
    ReviewOutcomeResponse,
    ReviewCardResponse,
    ReviewStatsResponse,
)
from app.services import FlashcardService, ReviewService

__all__ = ["router"]

router = APIRouter(prefix="/flashcards", tags=["Flashcards"])


@router.post(
    "/generate",
    dependencies=[Depends(rate_limit("owner_heavy", limit_attr="rate_limit_owner_heavy_per_minute"))],
    response_model=FlashcardGenerateResponse,
    summary="Generate flashcards",
)
async def generate_flashcards(
    payload: FlashcardGenerateRequest,
    flashcard_service: Annotated[FlashcardService, Depends(get_flashcard_service)],
    _current_user: Annotated[User, Depends(require_owner)],
) -> FlashcardGenerateResponse:
    """Generate flashcards for one or more transcript chunks.

    Args:
        payload: The generation request.
        flashcard_service: The ready flashcard service.
        _current_user: The authenticated caller.

    Returns:
        The generated flashcards and processing counts.
    """
    result = await flashcard_service.generate(day=payload.day, video_number=payload.video_number, force=payload.force)
    data = result.data
    return FlashcardGenerateResponse(
        cards=[
            FlashcardResponse(
                card_id=card.card_id,
                front=card.front,
                back=card.back,
                card_type=card.card_type,
                difficulty=card.difficulty,
                source=card.source,
            )
            for card in data.cards
        ],
        processed_file_count=data.processed_file_count,
        skipped_file_count=data.skipped_file_count,
    )


@router.post(
    "/review",
    response_model=ReviewOutcomeResponse,
    summary="Record a flashcard review grade",
)
async def review_flashcard(
    payload: FlashcardReviewRequest,
    flashcard_service: Annotated[FlashcardService, Depends(get_flashcard_service)],
    _current_user: Annotated[User, Depends(require_owner)],
) -> ReviewOutcomeResponse:
    """Record a self-assessed recall grade for a reviewed flashcard.

    Args:
        payload: The reviewed card id and submitted grade.
        flashcard_service: The ready flashcard service.
        _current_user: The authenticated caller.

    Returns:
        The review outcome, including the card's next review time.
    """
    result = await flashcard_service.review(card_id=payload.card_id, grade=ReviewGrade(payload.grade))
    outcome = result.data
    return ReviewOutcomeResponse(
        card_id=outcome.card_id,
        grade=outcome.grade.value,
        new_status=outcome.new_status,
        next_review_at=outcome.next_review_at,
    )


@router.get(
    "/due",
    response_model=list[ReviewCardResponse],
    summary="Fetch flashcards due for review",
)
async def get_due_flashcards(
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
    "/stats",
    response_model=ReviewStatsResponse,
    summary="Fetch flashcard mastery statistics",
)
async def get_flashcard_stats(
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


@router.get(
    "/{video_id}",
    response_model=FlashcardGenerateResponse,
    summary="Fetch a video's flashcards",
    description="Returns the flashcards stored for this EduNotes video (and only this video). "
    "It never generates anything: use POST /videos/{video_id}/study-materials to (re)generate. "
    "Legacy day-based generation remains available via POST /flashcards/generate.",
)
async def get_flashcards(
    video_id: int,
    flashcard_service: Annotated[FlashcardService, Depends(get_flashcard_service)],
    _current_user: Annotated[User, Depends(require_owner)],
) -> FlashcardGenerateResponse:
    """Fetch the stored flashcards of a video (owner only).

    Args:
        video_id: The EduNotes video id.
        flashcard_service: The ready flashcard service.
        _current_user: The authenticated caller.

    Returns:
        The video's flashcards (empty list if none were generated).
    """
    result = await flashcard_service.list_for_video(video_id=video_id)
    data = result.data
    return FlashcardGenerateResponse(
        cards=[
            FlashcardResponse(
                card_id=card.card_id,
                front=card.front,
                back=card.back,
                card_type=card.card_type,
                difficulty=card.difficulty,
                source=card.source,
            )
            for card in data.cards
        ],
        processed_file_count=data.processed_file_count,
        skipped_file_count=data.skipped_file_count,
    )
