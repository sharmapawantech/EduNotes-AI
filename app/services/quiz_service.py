"""Business orchestration for the quiz lifecycle.

``QuizService`` coordinates calling the Gateway Layer's
:class:`~app.gateways.quiz.QuizGateway` (which wraps the legacy
``quiz_generator.py`` module) to generate quizzes, and
:class:`~app.gateways.attempts.AttemptsGateway` (which wraps
``quiz_attempt.py``) to submit, evaluate, and report on attempts —
both gateways already own their persistence via the legacy Postgres
tables, so this service never performs SQL itself. It never generates
quiz questions or grades answers directly; that logic lives entirely
in the legacy modules the gateways wrap.
"""

from __future__ import annotations

from typing import Optional

from app.gateways import AttemptsGateway, GatewayManager, GatewayType, QuizGateway
from app.gateways import GatewayError as _GatewayError
from app.gateways.types import (
    LeaderboardEntry,
    QuizAttemptAnswer,
    QuizAttemptResult,
    QuizGenerationResult,
)
from app.services.base import BaseService
from app.services.exceptions import ExecutionError, ValidationError
from app.services.types import ServiceResult

__all__ = ["QuizService"]


class QuizService(BaseService):
    """Orchestrates generating quizzes and reporting on student attempts."""

    def __init__(
        self,
        *,
        gateway_manager: GatewayManager,
        settings: Optional[object] = None,
    ) -> None:
        """Bind this service to its required collaborators.

        Args:
            gateway_manager: Manager used to obtain the initialized
                :class:`~app.gateways.quiz.QuizGateway` and
                :class:`~app.gateways.attempts.AttemptsGateway`.
            settings: Application settings override, forwarded to
                :class:`~app.services.base.BaseService`.
        """
        super().__init__(
            name="quiz",
            description="Generates quizzes and reports on submitted attempts.",
            dependencies=("gateway_manager",),
            settings=settings,
        )
        self._gateway_manager = self._require_dependency(gateway_manager, "gateway_manager")

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    async def _quiz_gateway(self) -> QuizGateway:
        """Resolve the initialized quiz-generation gateway.

        Returns:
            The ready-to-use :class:`~app.gateways.quiz.QuizGateway`.
        """
        gateway = await self._gateway_manager.get_gateway(GatewayType.QUIZ)
        return gateway  # type: ignore[return-value]

    async def _attempts_gateway(self) -> AttemptsGateway:
        """Resolve the initialized quiz-attempts gateway.

        Returns:
            The ready-to-use :class:`~app.gateways.attempts.AttemptsGateway`.
        """
        gateway = await self._gateway_manager.get_gateway(GatewayType.ATTEMPTS)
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

    async def generate(
        self, *, day: Optional[int] = None, video_id: Optional[int] = None, force: bool = False
    ) -> ServiceResult[QuizGenerationResult]:
        """Generate (or reuse) the quiz for a course day or an EduNotes video.

        Args:
            day: The course day to generate a quiz for (legacy path).
            video_id: The EduNotes video to generate a quiz for. Exactly
                one of ``day`` / ``video_id`` must be given.
            force: Whether to delete and regenerate an existing quiz
                rather than reusing it.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            quiz-generation outcome.

        Raises:
            ExecutionError: If the quiz gateway fails to generate a
                quiz.
        """
        started_at = self._start_operation("generate")
        try:
            gateway = await self._quiz_gateway()
            result = await gateway.generate_quiz(day=day, video_id=video_id, force=force)
        except _GatewayError as exc:
            self._fail_operation("generate", started_at, exc)
            raise ExecutionError(f"Quiz generation failed: {exc}", service_name=self.name) from exc

        self._complete_operation("generate", started_at)
        return ServiceResult.ok(result, started_at=started_at)

    async def get_for_video(self, *, video_id: int) -> ServiceResult[Optional[QuizGenerationResult]]:
        """Fetch a video's stored quiz without generating one.

        Returns:
            A result wrapping the quiz, or ``None`` if the video has none.
        """
        started_at = self._start_operation("get_for_video")
        try:
            gateway = await self._quiz_gateway()
            result = await gateway.fetch_video_quiz(video_id=video_id)
        except _GatewayError as exc:
            self._fail_operation("get_for_video", started_at, exc)
            raise ExecutionError(f"Fetching the video quiz failed: {exc}", service_name=self.name) from exc
        self._complete_operation("get_for_video", started_at)
        return ServiceResult.ok(result, started_at=started_at)

    async def submit(
        self,
        *,
        day: int,
        student_name: str,
        roll_number: str,
        answers: list[QuizAttemptAnswer],
    ) -> ServiceResult[QuizAttemptResult]:
        """Submit a student's completed quiz attempt for grading.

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
            raise ExecutionError(f"Quiz submission failed: {exc}", service_name=self.name) from exc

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
        """Grade a completed quiz attempt.

        The wrapped legacy engine grades and persists an attempt in
        one atomic step — there is no separate "submit, then grade
        later" primitive — so this is equivalent to :meth:`submit`,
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

    async def statistics(self, *, day: int, limit: int = 20) -> ServiceResult[tuple[LeaderboardEntry, ...]]:
        """Fetch the ranked leaderboard for a day's quiz.

        Args:
            day: The course day to fetch statistics for.
            limit: Maximum number of leaderboard entries to return.

        Returns:
            A :class:`~app.services.types.ServiceResult` wrapping the
            ranked leaderboard.

        Raises:
            ExecutionError: If the attempts gateway fails.
        """
        started_at = self._start_operation("statistics")
        try:
            gateway = await self._attempts_gateway()
            entries = await gateway.get_leaderboard(day=day, limit=limit)
        except _GatewayError as exc:
            self._fail_operation("statistics", started_at, exc)
            raise ExecutionError(f"Fetching quiz statistics failed: {exc}", service_name=self.name) from exc

        self._complete_operation("statistics", started_at)
        return ServiceResult.ok(entries, started_at=started_at)

    async def history(
        self, *, day: int, student_name: str, roll_number: str
    ) -> ServiceResult[Optional[int]]:
        """Fetch a student's best recorded score for a day's quiz.

        This is the richest per-student history the wrapped legacy
        engine exposes — a running best score, not a full
        attempt-by-attempt log.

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
            raise ExecutionError(f"Fetching quiz history failed: {exc}", service_name=self.name) from exc

        self._complete_operation("history", started_at)
        return ServiceResult.ok(best_score, started_at=started_at)
