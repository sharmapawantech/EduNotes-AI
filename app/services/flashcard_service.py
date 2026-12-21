"""Business orchestration for the flashcard lifecycle.

``FlashcardService`` coordinates calling the Gateway Layer's
:class:`~app.gateways.flashcards.FlashcardsGateway` (which wraps the
legacy ``flashcard_generator.py`` module) to generate flashcards, and
:class:`~app.gateways.review.ReviewGateway` (which wraps
``flashcard_review.py``) to schedule reviews and track mastery — both
gateways already own their persistence via the legacy Postgres tables.
It never generates flashcard content or computes spaced-repetition
scheduling itself; that logic lives entirely in the legacy modules the
gateways wrap.
"""

from __future__ import annotations

from typing import Optional

from app.gateways import FlashcardsGateway, GatewayManager, GatewayType, ReviewGateway
from app.gateways import GatewayError as _GatewayError
from app.gateways.types import (
    FlashcardGenerationResult,
    ReviewCard,
    ReviewGrade,
    ReviewOutcome,
    ReviewStats,
)
from app.services.base import BaseService
from app.services.exceptions import ExecutionError
from app.services.types import ServiceResult

__all__ = ["FlashcardService"]


class FlashcardService(BaseService):
    """Orchestrates generating flashcards and tracking spaced-repetition review."""

    def __init__(
        self,
        *,
        gateway_manager: GatewayManager,
        settings: Optional[object] = None,
    ) -> None:
        """Bind this service to its required collaborators.

        Args:
            gateway_manager: Manager used to obtain the initialized
                :class:`~app.gateways.flashcards.FlashcardsGateway` and
                :class:`~app.gateways.review.ReviewGateway`.
            settings: Application settings override, forwarded to
                :class:`~app.services.base.BaseService`.
        """
        super().__init__(
            name="flashcard",
            description="Generates flashcards and tracks spaced-repetition review progress.",
            dependencies=("gateway_manager",),
            settings=settings,
        )
        self._gateway_manager = self._require_dependency(gateway_manager, "gateway_manager")

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    async def _flashcards_gateway(self) -> FlashcardsGateway:
        """Resolve the initialized flashcard-generation gateway.

        Returns:
            The ready-to-use :class:`~app.gateways.flashcards.FlashcardsGateway`.
        """
        gateway = await self._gateway_manager.get_gateway(GatewayType.FLASHCARDS)
        return gateway  # type: ignore[return-value]

    async def _review_gateway(self) -> ReviewGateway:
        """Resolve the initialized flashcard-review gateway.

        Returns:
            The ready-to-use :class:`~app.gateways.review.ReviewGateway`.
        """
        gateway = await self._gateway_manager.get_gateway(GatewayType.REVIEW)
        return gateway  # type: ignore[return-value]

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def generate(
        self,
        *,
        day: Optional[int] = None,
        video_number: Optional[int] = None,
        video_id: Optional[int] = None,
        force: bool = False,
    ) -> ServiceResult[FlashcardGenerationResult]:
        """Generate flashcards for one or more transcript chunks.

        Args:
            day: Restrict generation to a specific course day.
            video_number: Restrict generation to a specific video
                within ``day``.
            video_id: Generate for exactly one EduNotes video (cannot be
                combined with ``day``/``video_number``).
            force: Whether to regenerate flashcards for chunks that
                already have some.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            flashcard-generation outcome.

        Raises:
            ExecutionError: If the flashcards gateway fails.
        """
        started_at = self._start_operation("generate")
        try:
            gateway = await self._flashcards_gateway()
            result = await gateway.generate_flashcards(
                day=day, video_number=video_number, video_id=video_id, force=force
            )
        except _GatewayError as exc:
            self._fail_operation("generate", started_at, exc)
            raise ExecutionError(f"Flashcard generation failed: {exc}", service_name=self.name) from exc

        self._complete_operation("generate", started_at)
        return ServiceResult.ok(result, started_at=started_at)

    async def list_for_video(self, *, video_id: int) -> ServiceResult[FlashcardGenerationResult]:
        """Fetch a video's stored flashcards without generating any."""
        started_at = self._start_operation("list_for_video")
        try:
            gateway = await self._flashcards_gateway()
            result = await gateway.fetch_video_flashcards(video_id=video_id)
        except _GatewayError as exc:
            self._fail_operation("list_for_video", started_at, exc)
            raise ExecutionError(f"Fetching video flashcards failed: {exc}", service_name=self.name) from exc
        self._complete_operation("list_for_video", started_at)
        return ServiceResult.ok(result, started_at=started_at)

    async def review(self, *, card_id: int, grade: ReviewGrade) -> ServiceResult[ReviewOutcome]:
        """Record a self-assessed recall grade for a reviewed flashcard.

        This is also where a card's mastery status is updated — the
        wrapped legacy engine advances (or resets) a card's status as
        part of recording the grade, in one atomic step.

        Args:
            card_id: Identifier of the reviewed flashcard.
            grade: The self-assessed recall grade.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            review outcome, including the card's updated status and
            next review time.

        Raises:
            ExecutionError: If the review gateway fails (e.g.
                ``card_id`` does not exist).
        """
        started_at = self._start_operation("review")
        try:
            gateway = await self._review_gateway()
            outcome = await gateway.submit_review(card_id=card_id, grade=grade)
        except _GatewayError as exc:
            self._fail_operation("review", started_at, exc)
            raise ExecutionError(f"Flashcard review failed: {exc}", service_name=self.name) from exc

        self._complete_operation("review", started_at)
        return ServiceResult.ok(outcome, started_at=started_at)

    async def mastered(self) -> ServiceResult[ReviewStats]:
        """Fetch overall and per-source flashcard mastery statistics.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            current review/mastery statistics.

        Raises:
            ExecutionError: If the review gateway fails.
        """
        started_at = self._start_operation("mastered")
        try:
            gateway = await self._review_gateway()
            stats = await gateway.get_stats()
        except _GatewayError as exc:
            self._fail_operation("mastered", started_at, exc)
            raise ExecutionError(f"Fetching mastery statistics failed: {exc}", service_name=self.name) from exc

        self._complete_operation("mastered", started_at)
        return ServiceResult.ok(stats, started_at=started_at)

    async def next_due(
        self, *, day: Optional[int] = None, show_all: bool = False
    ) -> ServiceResult[tuple[ReviewCard, ...]]:
        """Fetch flashcards currently due for review.

        Args:
            day: Restrict to a specific course day.
            show_all: Whether to return up to 50 due cards instead of
                the default 20.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            due cards, in priority order.

        Raises:
            ExecutionError: If the review gateway fails.
        """
        started_at = self._start_operation("next_due")
        try:
            gateway = await self._review_gateway()
            cards = await gateway.get_due_cards(day=day, show_all=show_all)
        except _GatewayError as exc:
            self._fail_operation("next_due", started_at, exc)
            raise ExecutionError(f"Fetching due flashcards failed: {exc}", service_name=self.name) from exc

        self._complete_operation("next_due", started_at)
        return ServiceResult.ok(cards, started_at=started_at)
