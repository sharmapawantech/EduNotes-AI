"""Business orchestration for flashcard review scheduling.

``ReviewService`` coordinates calling the Gateway Layer's
:class:`~app.gateways.review.ReviewGateway` (which wraps the legacy
``flashcard_review.py`` module) to surface what is due for review
(:meth:`schedule`), record a completed review
(:meth:`complete`), and report queue depth (:meth:`pending`). It never
computes spaced-repetition scheduling itself; that logic lives
entirely in the legacy module the gateway wraps.
"""

from __future__ import annotations

from typing import Optional

from app.gateways import GatewayManager, GatewayType, ReviewGateway
from app.gateways import GatewayError as _GatewayError
from app.gateways.types import ReviewCard, ReviewGrade, ReviewOutcome, ReviewStats
from app.services.base import BaseService
from app.services.exceptions import ExecutionError
from app.services.types import ServiceResult

__all__ = ["ReviewService"]


class ReviewService(BaseService):
    """Orchestrates flashcard review scheduling and queue depth reporting."""

    def __init__(
        self,
        *,
        gateway_manager: GatewayManager,
        settings: Optional[object] = None,
    ) -> None:
        """Bind this service to its required collaborators.

        Args:
            gateway_manager: Manager used to obtain the initialized
                :class:`~app.gateways.review.ReviewGateway`.
            settings: Application settings override, forwarded to
                :class:`~app.services.base.BaseService`.
        """
        super().__init__(
            name="review",
            description="Schedules flashcard reviews and reports on the review queue.",
            dependencies=("gateway_manager",),
            settings=settings,
        )
        self._gateway_manager = self._require_dependency(gateway_manager, "gateway_manager")

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    async def _gateway(self) -> ReviewGateway:
        """Resolve the initialized review gateway.

        Returns:
            The ready-to-use :class:`~app.gateways.review.ReviewGateway`.
        """
        gateway = await self._gateway_manager.get_gateway(GatewayType.REVIEW)
        return gateway  # type: ignore[return-value]

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def schedule(
        self, *, day: Optional[int] = None, show_all: bool = False
    ) -> ServiceResult[tuple[ReviewCard, ...]]:
        """Fetch the flashcards currently scheduled (due) for review.

        Args:
            day: Restrict to a specific course day.
            show_all: Whether to return up to 50 due cards instead of
                the default 20.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            due cards, in the legacy engine's priority order.

        Raises:
            ExecutionError: If the review gateway fails.
        """
        started_at = self._start_operation("schedule")
        try:
            gateway = await self._gateway()
            cards = await gateway.get_due_cards(day=day, show_all=show_all)
        except _GatewayError as exc:
            self._fail_operation("schedule", started_at, exc)
            raise ExecutionError(f"Fetching review schedule failed: {exc}", service_name=self.name) from exc

        self._complete_operation("schedule", started_at)
        return ServiceResult.ok(cards, started_at=started_at)

    async def complete(self, *, card_id: int, grade: ReviewGrade) -> ServiceResult[ReviewOutcome]:
        """Record a completed review for a single flashcard.

        Args:
            card_id: Identifier of the reviewed flashcard.
            grade: The self-assessed recall grade.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            review outcome, including the card's next review time.

        Raises:
            ExecutionError: If the review gateway fails (e.g.
                ``card_id`` does not exist).
        """
        started_at = self._start_operation("complete")
        try:
            gateway = await self._gateway()
            outcome = await gateway.submit_review(card_id=card_id, grade=grade)
        except _GatewayError as exc:
            self._fail_operation("complete", started_at, exc)
            raise ExecutionError(f"Completing review failed: {exc}", service_name=self.name) from exc

        self._complete_operation("complete", started_at)
        return ServiceResult.ok(outcome, started_at=started_at)

    async def pending(self, *, day: Optional[int] = None) -> ServiceResult[int]:
        """Count flashcards currently pending (due) for review.

        Args:
            day: Restrict the count to a specific course day. When
                omitted, the overall due-now count from
                :meth:`~app.gateways.review.ReviewGateway.get_stats`
                is used rather than a day-scoped card fetch.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            number of cards currently due.

        Raises:
            ExecutionError: If the review gateway fails.
        """
        started_at = self._start_operation("pending")
        try:
            gateway = await self._gateway()
            if day is not None:
                due_cards = await gateway.get_due_cards(day=day, show_all=True)
                count = len(due_cards)
            else:
                stats = await gateway.get_stats()
                count = stats.due_now_cards
        except _GatewayError as exc:
            self._fail_operation("pending", started_at, exc)
            raise ExecutionError(f"Fetching pending review count failed: {exc}", service_name=self.name) from exc

        self._complete_operation("pending", started_at)
        return ServiceResult.ok(count, started_at=started_at)

    async def stats(self) -> ServiceResult[ReviewStats]:
        """Fetch overall and per-source flashcard review statistics.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            current review statistics (total, new, learning, mastered
            and due-now card counts, plus a per-source breakdown).

        Raises:
            ExecutionError: If the review gateway fails.
        """
        started_at = self._start_operation("stats")
        try:
            gateway = await self._gateway()
            stats = await gateway.get_stats()
        except _GatewayError as exc:
            self._fail_operation("stats", started_at, exc)
            raise ExecutionError(f"Fetching review statistics failed: {exc}", service_name=self.name) from exc

        self._complete_operation("stats", started_at)
        return ServiceResult.ok(stats, started_at=started_at)
