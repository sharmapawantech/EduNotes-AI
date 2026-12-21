"""Attempts gateway — wraps the legacy ``quiz_attempt.py`` module.

Isolates quiz-attempt evaluation, best-score tracking, CSV export, and
leaderboard retrieval behind a stable, async, enterprise interface.
Nothing outside this module may import ``quiz_attempt`` directly.

``quiz_attempt.py`` already exposes plain, non-interactive functions
(``connect_db``, ``get_quiz``, ``get_questions``, ``get_best_score``,
``save_attempt``, ``export_csv``) guarded by
``if __name__ == "__main__":``. Scoring itself — comparing a
submitted option against ``question["answer"]`` — is the evaluation
logic this gateway file contract explicitly asks for ("attempts.py:
evaluate attempts, normalize evaluation"); it is trivial equality
comparison, not AI logic, so implementing it here duplicates nothing.

Two further points worth knowing before wiring this up:

* Interactive terminal helpers (``run_quiz``, ``print_question``,
  blocking ``input()`` calls) are a CLI concern and are never called
  from this gateway.
* ``show_leaderboard`` only prints; it has no return value to
  normalize. :meth:`AttemptsGateway.get_leaderboard` therefore runs
  its own read-only ``SELECT``, identical to the query embedded in
  ``show_leaderboard``, against the exact schema
  ``quiz_generator.CREATE_ATTEMPTS_TABLE`` defines. This is a plain
  ranking query, not AI logic.
"""

from __future__ import annotations

import asyncio
import csv
import logging
from pathlib import Path
from typing import Any

from app.gateways.base import BaseGateway
from app.gateways.exceptions import (
    GatewayExecutionError,
    GatewayInitializationError,
    GatewayValidationError,
    LegacyModuleError,
)
from app.gateways.types import (
    GatewayHealth,
    GatewayHealthStatus,
    GatewayType,
    LeaderboardEntry,
    QuizAttemptAnswer,
    QuizAttemptResult,
    QuizExportResult,
)

logger = logging.getLogger(__name__)


class AttemptsGateway(BaseGateway[QuizAttemptResult]):
    """Gateway wrapping the legacy quiz-attempt evaluation and reporting engine."""

    def __init__(self) -> None:
        """Initialize gateway state; all configuration comes from the legacy module."""
        super().__init__(gateway_type=GatewayType.ATTEMPTS)
        self._legacy_module: Any = None

    async def initialize(self) -> None:
        """Import the legacy ``quiz_attempt`` module and verify connectivity.

        Raises:
            GatewayInitializationError: If the legacy module cannot be
                imported or the database connection fails.
        """
        try:
            from legacy_ai import quiz_attempt as legacy_attempts
        except ImportError as exc:
            raise GatewayInitializationError(
                "Could not import legacy 'quiz_attempt' module. Ensure "
                "legacy_ai/quiz_attempt.py and its dependencies "
                "(psycopg2-binary) are installed and importable.",
                gateway_name=self.gateway_type.value,
            ) from exc

        try:
            from app.config import get_settings

            settings = get_settings()
            legacy_attempts.DB_CONFIG = {
                "host": settings.database.host,
                "port": int(settings.database.port),
                "database": settings.database.name,
                "user": settings.database.user,
                "password": settings.database.password.get_secret_value(),
            }
        except Exception:  # noqa: BLE001
            pass

        self._legacy_module = legacy_attempts

        try:
            conn = await asyncio.to_thread(legacy_attempts.connect_db)
            await asyncio.to_thread(conn.close)
        except ConnectionError as exc:
            raise GatewayInitializationError(
                f"Attempts gateway could not connect to the database: {exc}",
                gateway_name=self.gateway_type.value,
            ) from exc

        self._initialized = True
        logger.info("AttemptsGateway initialized.")

    async def validate(self, **kwargs: Any) -> None:
        """Validate attempt-evaluation input.

        Args:
            **kwargs: Expects ``day``, ``student_name``,
                ``roll_number``, and ``answers``.

        Raises:
            GatewayValidationError: If a required value is missing or
                malformed.
        """
        day = kwargs.get("day")
        if not isinstance(day, int) or day < 1:
            raise GatewayValidationError(
                "day must be a positive integer.", gateway_name=self.gateway_type.value
            )
        if "student_name" in kwargs or "roll_number" in kwargs:
            if not str(kwargs.get("student_name") or "").strip():
                raise GatewayValidationError(
                    "student_name is required and must be non-empty.",
                    gateway_name=self.gateway_type.value,
                )
            if not str(kwargs.get("roll_number") or "").strip():
                raise GatewayValidationError(
                    "roll_number is required and must be non-empty.",
                    gateway_name=self.gateway_type.value,
                )
            answers = kwargs.get("answers")
            if not answers:
                raise GatewayValidationError(
                    "answers must be a non-empty sequence of QuizAttemptAnswer.",
                    gateway_name=self.gateway_type.value,
                )

    async def execute(self, **kwargs: Any) -> QuizAttemptResult:
        """Generic entry point delegating to :meth:`evaluate_attempt`.

        Args:
            **kwargs: Forwarded to :meth:`evaluate_attempt`.

        Returns:
            The normalized attempt evaluation result.
        """
        return await self.evaluate_attempt(**kwargs)

    async def evaluate_attempt(
        self,
        *,
        day: int,
        student_name: str,
        roll_number: str,
        answers: list[QuizAttemptAnswer],
    ) -> QuizAttemptResult:
        """Evaluate and persist a completed quiz attempt.

        Args:
            day: The course day the attempt was for.
            student_name: Name of the attempting student.
            roll_number: Roll/ID number of the attempting student.
            answers: The student's submitted answers, one per
                question attempted.

        Returns:
            The normalized evaluation result.

        Raises:
            GatewayNotInitializedError: If called before
                :meth:`initialize`.
            GatewayValidationError: If required fields are missing.
            LegacyModuleError: If no quiz or questions exist for
                ``day``.
        """
        self._ensure_initialized()
        await self.validate(
            day=day, student_name=student_name, roll_number=roll_number, answers=answers
        )

        module = self._legacy_module
        conn = await asyncio.to_thread(module.connect_db)
        try:
            quiz = await asyncio.to_thread(module.get_quiz, conn, day)
            if quiz is None:
                raise LegacyModuleError(
                    f"No quiz exists for day {day}. Generate it first.",
                    gateway_name=self.gateway_type.value,
                )

            questions = await asyncio.to_thread(module.get_questions, conn, quiz["id"])
            if not questions:
                raise LegacyModuleError(
                    f"Quiz for day {day} has no questions.",
                    gateway_name=self.gateway_type.value,
                )

            submitted = {answer.question_id: answer.selected_option for answer in answers}
            score = 0
            per_question_results: list[bool] = []
            answers_record: dict[str, Any] = {}

            for question in questions:
                selected = submitted.get(question["id"])
                correct = selected is not None and selected == question["answer"]
                per_question_results.append(correct)
                if correct:
                    score += 1
                answers_record[str(question["id"])] = {
                    "user_answer": selected,
                    "correct_answer": question["answer"],
                    "correct": correct,
                }

            is_best, previous_best = await asyncio.to_thread(
                module.save_attempt,
                conn,
                quiz["id"],
                student_name,
                roll_number,
                score,
                answers_record,
            )
        finally:
            await asyncio.to_thread(conn.close)

        total_questions = module.TOTAL_QUESTIONS
        return QuizAttemptResult(
            day=day,
            student_name=student_name,
            roll_number=roll_number,
            score=score,
            total_questions=total_questions,
            passed=score >= module.PASSING_MARKS,
            is_new_best=is_best,
            previous_best_score=previous_best,
            per_question_results=tuple(per_question_results),
        )

    async def get_best_score(
        self, *, day: int, student_name: str, roll_number: str
    ) -> int | None:
        """Fetch a student's best recorded score for a day's quiz.

        Args:
            day: The course day.
            student_name: Name of the student.
            roll_number: Roll/ID number of the student.

        Returns:
            The best score, or ``None`` if the student has no
            attempts on record.

        Raises:
            GatewayNotInitializedError: If called before
                :meth:`initialize`.
            LegacyModuleError: If no quiz exists for ``day``.
        """
        self._ensure_initialized()
        module = self._legacy_module
        conn = await asyncio.to_thread(module.connect_db)
        try:
            quiz = await asyncio.to_thread(module.get_quiz, conn, day)
            if quiz is None:
                raise LegacyModuleError(
                    f"No quiz exists for day {day}.",
                    gateway_name=self.gateway_type.value,
                )
            return await asyncio.to_thread(
                module.get_best_score, conn, quiz["id"], student_name, roll_number
            )
        finally:
            await asyncio.to_thread(conn.close)

    async def get_leaderboard(self, *, day: int, limit: int = 20) -> tuple[LeaderboardEntry, ...]:
        """Fetch the ranked leaderboard for a day's quiz.

        Args:
            day: The course day.
            limit: Maximum number of ranked entries to return.

        Returns:
            The normalized leaderboard, ordered by best score
            descending.

        Raises:
            GatewayNotInitializedError: If called before
                :meth:`initialize`.
            GatewayValidationError: If ``day`` or ``limit`` is
                invalid.
        """
        self._ensure_initialized()
        if not isinstance(day, int) or day < 1:
            raise GatewayValidationError(
                "day must be a positive integer.", gateway_name=self.gateway_type.value
            )
        if not isinstance(limit, int) or limit < 1:
            raise GatewayValidationError(
                "limit must be a positive integer.",
                gateway_name=self.gateway_type.value,
            )

        module = self._legacy_module
        conn = await asyncio.to_thread(module.connect_db)
        try:
            rows = await asyncio.to_thread(self._leaderboard_query_sync, conn, day, limit)
        finally:
            await asyncio.to_thread(conn.close)

        return tuple(
            LeaderboardEntry(
                rank=int(row[0]),
                student_name=row[1],
                roll_number=row[2],
                best_score=row[3],
                passed=row[3] >= module.PASSING_MARKS,
            )
            for row in rows
        )

    def _leaderboard_query_sync(self, conn: Any, day: int, limit: int) -> list[tuple[Any, ...]]:
        """Run the ranking query mirrored from the legacy ``show_leaderboard``.

        Args:
            conn: An open ``psycopg2`` connection.
            day: The course day to rank.
            limit: Maximum number of rows to return.

        Returns:
            Raw ``(rank, student_name, roll_number, best_score)`` rows.
        """
        cursor = conn.cursor()
        try:
            cursor.execute(
                """
                SELECT
                    ROW_NUMBER() OVER (ORDER BY MAX(qa.score) DESC) AS rank,
                    qa.student_name,
                    qa.roll_number,
                    MAX(qa.score) AS best_score
                FROM quiz_attempts qa
                JOIN quizzes q ON q.id = qa.quiz_id
                WHERE q.day = %s
                GROUP BY qa.student_name, qa.roll_number
                ORDER BY best_score DESC
                LIMIT %s;
                """,
                (day, limit),
            )
            return cursor.fetchall()
        finally:
            cursor.close()

    async def export_results(self, *, day: int | None = None) -> QuizExportResult:
        """Export best-score results to CSV, scoped to a day or covering every day.

        Args:
            day: Restrict the export to a specific course day, or
                ``None`` to export every day's results.

        Returns:
            The normalized export result.

        Raises:
            GatewayNotInitializedError: If called before
                :meth:`initialize`.
            LegacyModuleError: If no attempts exist to export.
        """
        self._ensure_initialized()
        module = self._legacy_module
        conn = await asyncio.to_thread(module.connect_db)
        try:
            files_before = set(module.EXPORT_DIR.glob("*.csv")) if module.EXPORT_DIR.exists() else set()
            await asyncio.to_thread(module.export_csv, conn, day)
        finally:
            await asyncio.to_thread(conn.close)

        files_after = set(module.EXPORT_DIR.glob("*.csv")) if module.EXPORT_DIR.exists() else set()
        new_files = files_after - files_before
        if not new_files:
            raise LegacyModuleError(
                "Legacy export engine produced no output (no attempts to export?).",
                gateway_name=self.gateway_type.value,
            )
        export_path = max(new_files, key=lambda path: path.stat().st_mtime)

        row_count = self._count_csv_rows(export_path)
        return QuizExportResult(export_path=str(export_path), row_count=row_count, day=day)

    def _count_csv_rows(self, path: Path) -> int:
        """Count data rows in a CSV file, excluding its header.

        Args:
            path: Path of the CSV file.

        Returns:
            The number of data rows.

        Raises:
            GatewayExecutionError: If the file cannot be read.
        """
        try:
            with path.open("r", newline="", encoding="utf-8") as handle:
                return max(sum(1 for _ in csv.reader(handle)) - 1, 0)
        except OSError as exc:
            raise GatewayExecutionError(
                f"Could not read exported CSV at {path}: {exc}",
                gateway_name=self.gateway_type.value,
            ) from exc

    async def health_check(self) -> GatewayHealth:
        """Report whether the legacy module is importable and the database reachable.

        Returns:
            The gateway's current health status.
        """
        if not self._initialized or self._legacy_module is None:
            return GatewayHealth(
                status=GatewayHealthStatus.UNHEALTHY,
                gateway_type=self.gateway_type,
                detail="Gateway is not initialized.",
            )
        try:
            conn = await asyncio.to_thread(self._legacy_module.connect_db)
            await asyncio.to_thread(conn.close)
        except ConnectionError as exc:
            return GatewayHealth(
                status=GatewayHealthStatus.UNHEALTHY,
                gateway_type=self.gateway_type,
                detail=f"Database unreachable: {exc}",
            )
        return GatewayHealth(
            status=GatewayHealthStatus.HEALTHY,
            gateway_type=self.gateway_type,
        )

    async def shutdown(self) -> None:
        """Release the reference to the legacy module."""
        self._legacy_module = None
        self._initialized = False
        logger.info("AttemptsGateway shut down.")
