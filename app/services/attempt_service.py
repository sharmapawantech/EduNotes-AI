"""Business orchestration for attempt submission and history.

``AttemptService`` coordinates calling the Gateway Layer's
:class:`~app.gateways.attempts.AttemptsGateway` (which wraps the
legacy ``quiz_attempt.py`` module) for quiz attempts, and
:class:`~app.gateways.review.ReviewGateway` (which wraps
``flashcard_review.py``) for flashcard attempts. Both gateways already
own their persistence via the legacy Postgres tables, so this service
never performs SQL itself. It never grades a quiz or computes review
scheduling directly; that logic lives entirely in the legacy modules
the gateways wrap.
"""

from __future__ import annotations

from typing import Optional

from app.gateways import AttemptsGateway, GatewayManager, GatewayType, ReviewGateway
from app.gateways import GatewayError as _GatewayError
from app.gateways.types import QuizAttemptAnswer, QuizAttemptResult, ReviewGrade, ReviewOutcome
from app.services.base import BaseService
from app.services.exceptions import ExecutionError, ValidationError
from app.services.types import ServiceResult

__all__ = ["AttemptService"]


class AttemptService(BaseService):
    """Orchestrates submitting and reporting on quiz and flashcard attempts."""

    def __init__(
        self,
        *,
        gateway_manager: GatewayManager,
        settings: Optional[object] = None,
    ) -> None:
        """Bind this service to its required collaborators.

        Args:
            gateway_manager: Manager used to obtain the initialized
                :class:`~app.gateways.attempts.AttemptsGateway` and
                :class:`~app.gateways.review.ReviewGateway`.
            settings: Application settings override, forwarded to
                :class:`~app.services.base.BaseService`.
        """
        super().__init__(
            name="attempt",
            description="Submits and reports on quiz and flashcard attempts.",
            dependencies=("gateway_manager",),
            settings=settings,
        )
        self._gateway_manager = self._require_dependency(gateway_manager, "gateway_manager")

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    async def _attempts_gateway(self) -> AttemptsGateway:
        """Resolve the initialized quiz-attempts gateway.

        Returns:
            The ready-to-use :class:`~app.gateways.attempts.AttemptsGateway`.
        """
        gateway = await self._gateway_manager.get_gateway(GatewayType.ATTEMPTS)
        return gateway  # type: ignore[return-value]

    async def _review_gateway(self) -> ReviewGateway:
        """Resolve the initialized flashcard-review gateway.

        Returns:
            The ready-to-use :class:`~app.gateways.review.ReviewGateway`.
        """
        gateway = await self._gateway_manager.get_gateway(GatewayType.REVIEW)
        return gateway  # type: ignore[return-value]

    def _validate_student(self, student_name: str, roll_number: str) -> None:
        """Reject missing student identifiers before any gateway call.

        Args:
            student_name: Name of the attempting student.
            roll_number: Roll/ID number of the attempting student.

        Raises:
            ValidationError: If either argument is empty.
        """
        if not student_name or not roll_number:
            raise ValidationError(
                "student_name and roll_number must both be provided.", service_name=self.name
            )

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    async def submit(
        self,
        *,
        day: int,
        student_name: str,
        roll_number: str,
        answers: list[QuizAttemptAnswer],
    ) -> ServiceResult[QuizAttemptResult]:
        """Submit a student's quiz attempt for grading.

        Args:
            day: The course day the attempt is for.
            student_name: Name of the attempting student.
            roll_number: Roll/ID number of the attempting student.
            answers: The student's submitted answers.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            graded attempt.

        Raises:
            ValidationError: If ``student_name`` or ``roll_number`` is
                empty.
            ExecutionError: If the attempts gateway fails (e.g. no
                quiz exists for ``day``).
        """
        started_at = self._start_operation("submit")
        self._validate_student(student_name, roll_number)
        try:
            gateway = await self._attempts_gateway()
            result = await gateway.evaluate_attempt(
                day=day, student_name=student_name, roll_number=roll_number, answers=answers
            )
        except _GatewayError as exc:
            self._fail_operation("submit", started_at, exc)
            raise ExecutionError(f"Attempt submission failed: {exc}", service_name=self.name) from exc

        self._complete_operation("submit", started_at)
        return ServiceResult.ok(result, started_at=started_at)

    async def evaluate(
        self,
        *,
        day: int,
        student_name: str,
        roll_number: str,
        answers: list[QuizAttemptAnswer],
    ) -> ServiceResult[QuizAttemptResult]:
        """Grade a quiz attempt.

        The wrapped legacy engine grades and persists an attempt in
        one atomic step, so this is equivalent to :meth:`submit`,
        exposed separately to satisfy the Service Layer's explicit
        submit/evaluate contract distinction.

        Args:
            day: The course day the attempt is for.
            student_name: Name of the attempting student.
            roll_number: Roll/ID number of the attempting student.
            answers: The student's submitted answers.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            graded attempt.

        Raises:
            ValidationError: If ``student_name`` or ``roll_number`` is
                empty.
            ExecutionError: If the attempts gateway fails.
        """
        started_at = self._start_operation("evaluate")
        result = await self.submit(
            day=day, student_name=student_name, roll_number=roll_number, answers=answers
        )
        self._complete_operation("evaluate", started_at)
        return result

    async def submit_flashcard(self, *, card_id: int, grade: ReviewGrade) -> ServiceResult[ReviewOutcome]:
        """Submit a flashcard review attempt.

        Args:
            card_id: Identifier of the reviewed flashcard.
            grade: The self-assessed recall grade.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            review outcome.

        Raises:
            ExecutionError: If the review gateway fails (e.g.
                ``card_id`` does not exist).
        """
        started_at = self._start_operation("submit_flashcard")
        try:
            gateway = await self._review_gateway()
            outcome = await gateway.submit_review(card_id=card_id, grade=grade)
        except _GatewayError as exc:
            self._fail_operation("submit_flashcard", started_at, exc)
            raise ExecutionError(f"Flashcard attempt submission failed: {exc}", service_name=self.name) from exc

        self._complete_operation("submit_flashcard", started_at)
        return ServiceResult.ok(outcome, started_at=started_at)

    async def history(
        self, *, day: int, student_name: str, roll_number: str
    ) -> ServiceResult[Optional[int]]:
        """Fetch a student's best recorded quiz score for a day.

        Args:
            day: The course day.
            student_name: Name of the student.
            roll_number: Roll/ID number of the student.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            student's best score, or ``None`` if they have no attempts
            on record.

        Raises:
            ValidationError: If ``student_name`` or ``roll_number`` is
                empty.
            ExecutionError: If the attempts gateway fails.
        """
        started_at = self._start_operation("history")
        self._validate_student(student_name, roll_number)
        try:
            gateway = await self._attempts_gateway()
            best_score = await gateway.get_best_score(
                day=day, student_name=student_name, roll_number=roll_number
            )
        except _GatewayError as exc:
            self._fail_operation("history", started_at, exc)
            raise ExecutionError(f"Fetching attempt history failed: {exc}", service_name=self.name) from exc

        self._complete_operation("history", started_at)
        return ServiceResult.ok(best_score, started_at=started_at)
